from rest_framework import serializers

from apps.teams.models import District, Patrol, Team, TeamRequest
from apps.teams.services import get_team_request_outcome, is_zhr_email
from apps.users.api.serializers import UserSerializer


class PatrolSerializer(serializers.ModelSerializer):
    class Meta:
        model = Patrol
        fields = ["id", "name", "team"]


class TeamMetaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Team
        fields = ["id", "name", "short_name", "district", "is_verified", "organization"]


class DistrictSerializer(serializers.ModelSerializer):
    class Meta:
        model = District
        fields = ["id", "name"]


class TeamSerializer(serializers.ModelSerializer):
    district = DistrictSerializer()
    patrols = PatrolSerializer(many=True)

    class Meta:
        model = Team
        fields = [
            "id",
            "name",
            "short_name",
            "district",
            "is_verified",
            "patrols",
            "organization",
        ]

    def get_fields(self):
        """Verification and organization come from the reviewed team request."""
        fields = super().get_fields()
        user = getattr(self.context.get("request"), "user", None)
        if not getattr(user, "is_staff", False):
            fields["is_verified"].read_only = True
            fields["organization"].read_only = True
        return fields


class TeamRequestSerializer(serializers.ModelSerializer):
    # Read-only fields for existing requests
    team = TeamSerializer(read_only=True)
    created_by = UserSerializer(read_only=True)
    accepted_by_id = serializers.UUIDField(read_only=True)
    approval_outcome = serializers.SerializerMethodField()

    # Write-only fields for creation
    team_name = serializers.CharField(
        max_length=200, write_only=True, required=False, help_text="Full team name"
    )
    team_short_name = serializers.CharField(
        max_length=20, write_only=True, required=False, help_text="Short team name"
    )
    district = serializers.UUIDField(
        write_only=True, required=False, help_text="District UUID"
    )
    organization = serializers.IntegerField(
        write_only=True,
        required=False,
        help_text="0 for Male Scouts, 1 for Female Scouts",
    )
    patrols = serializers.ListField(
        child=serializers.CharField(max_length=100),
        write_only=True,
        required=False,
        help_text="List of patrol names",
    )
    user_patrol = serializers.CharField(
        max_length=100,
        write_only=True,
        required=False,
        help_text="Which patrol the user belongs to",
    )

    class Meta:
        model = TeamRequest
        fields = [
            # Read-only fields
            "id",
            "team",
            "created_by",
            "accepted_by",
            "accepted_by_id",
            "status",
            "created_at",
            "notes",
            "approval_outcome",
            # Read-write field
            "function_level",
            # Write-only fields for creation
            "team_name",
            "team_short_name",
            "district",
            "organization",
            "patrols",
            "user_patrol",
        ]
        read_only_fields = [
            "id",
            "team",
            "created_by",
            "accepted_by",
            "accepted_by_id",
            "status",
            "created_at",
            "notes",
            "approval_outcome",
        ]

    def get_approval_outcome(self, obj):
        return get_team_request_outcome(obj)

    def validate_district(self, value):
        if value is None:
            return value
        try:
            District.objects.get(id=value)
        except District.DoesNotExist:
            raise serializers.ValidationError("District does not exist")
        return value

    def validate_organization(self, value):
        if value is not None and value not in [0, 1]:
            raise serializers.ValidationError("Organization must be 0 or 1")
        return value

    def validate_patrols(self, value):
        if value:
            # Remove empty strings and strip whitespace
            cleaned_patrols = [name.strip() for name in value if name.strip()]
            if not cleaned_patrols:
                raise serializers.ValidationError(
                    "At least one non-empty patrol name is required"
                )
            return cleaned_patrols
        return value

    def validate(self, attrs):
        # Only validate creation fields if we're creating
        if self.instance is None:  # Creating new instance
            required_fields = [
                "team_name",
                "team_short_name",
                "district",
                "organization",
                "patrols",
                "function_level",
            ]
            for field in required_fields:
                if field not in attrs or attrs[field] is None:
                    raise serializers.ValidationError(
                        f"{field} is required for creation"
                    )
        return attrs

    def create(self, validated_data):
        # Extract team and patrol data
        team_data = {
            "name": validated_data.pop("team_name"),
            "short_name": validated_data.pop("team_short_name"),
            "district_id": validated_data.pop("district"),
            "organization": validated_data.pop("organization"),
            "is_verified": False,
        }
        patrols = validated_data.pop("patrols")
        user_patrol = validated_data.pop("user_patrol", None)

        # Create the team
        team = Team.objects.create(**team_data)

        # Create patrols
        for patrol_name in patrols:
            team.patrols.create(name=patrol_name)

        # Set user's patrol and function
        user = self.context["request"].user
        if user_patrol:
            user.patrol = (
                team.patrols.filter(name=user_patrol).first() or team.patrols.first()
            )
        else:
            user.patrol = team.patrols.first()
        user.function = 0
        user.save()

        # Create team request
        initial_status = (
            "pending_verification"
            if is_zhr_email(user.email) and not user.email_verified
            else "submitted"
        )
        team_request = TeamRequest.objects.create(
            created_by=user,
            team=team,
            function_level=validated_data["function_level"],
            status=initial_status,
        )

        return team_request


class TeamRequestActionSerializer(serializers.Serializer):
    note = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=True, max_length=5000
    )
    send_email = serializers.BooleanField(required=False, default=True)
    send_note = serializers.BooleanField(required=False, default=False)

    def validate(self, attrs):
        if attrs["send_note"] and not attrs["send_email"]:
            raise serializers.ValidationError(
                {"send_note": "Notatkę można wysłać tylko razem z powiadomieniem."}
            )
        return attrs
