from unittest.mock import patch

from django.core import mail
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.teams.models import District, Patrol, Team, TeamRequest
from apps.users.models import User


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class TeamRequestApiTests(APITestCase):
    def setUp(self):
        self.district = District.objects.create(name="Okręg testowy")

    def create_user(self, email, *, email_verified=False, is_superuser=False):
        user = User.objects.create(
            email=email,
            first_name="Jan",
            last_name="Testowy",
            email_verified=email_verified,
            is_staff=is_superuser,
            is_superuser=is_superuser,
        )
        user.set_password("test-password")
        user.save()
        return user

    def request_payload(self):
        return {
            "team_name": "1 Testowa Drużyna",
            "team_short_name": "1 TD",
            "district": str(self.district.id),
            "organization": 0,
            "patrols": ["Kadra", "Pierwszy"],
            "user_patrol": "Kadra",
            "function_level": 4,
        }

    def create_existing_request(self, user, status_value="submitted"):
        team = Team.objects.create(
            name="Istniejąca Drużyna",
            short_name="ID",
            district=self.district,
            organization=0,
        )
        patrol = Patrol.objects.create(name="Kadra", team=team)
        user.patrol = patrol
        user.save(update_fields=["patrol"])
        return TeamRequest.objects.create(
            created_by=user,
            team=team,
            function_level=4,
            status=status_value,
        )

    def test_verified_zhr_request_is_approved_without_admin_request_email(self):
        user = self.create_user("jan@zhr.pl", email_verified=True)
        self.client.force_authenticate(user)

        with (
            patch("apps.teams.api.views.threading.Thread") as thread,
            patch.object(
                TeamRequest.objects,
                "select_for_update",
                wraps=TeamRequest.objects.select_for_update,
            ) as select_for_update,
        ):
            response = self.client.post(
                "/api/team-requests/", self.request_payload(), format="json"
            )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["status"], "approved")
        self.assertEqual(response.data["approval_outcome"], "auto_approved")
        request_obj = TeamRequest.objects.get(pk=response.data["id"])
        request_obj.team.refresh_from_db()
        user.refresh_from_db()
        self.assertTrue(request_obj.team.is_verified)
        self.assertEqual(user.function, 4)
        thread.assert_not_called()
        select_for_update.assert_called_once_with(of=("self",))

    def test_unverified_zhr_request_waits_for_email_verification(self):
        user = self.create_user("jan@zhr.pl")
        self.client.force_authenticate(user)

        with patch("apps.teams.api.views.threading.Thread") as thread:
            response = self.client.post(
                "/api/team-requests/", self.request_payload(), format="json"
            )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["status"], "pending_verification")
        self.assertEqual(response.data["approval_outcome"], "can_auto_approve")
        thread.assert_not_called()

    def test_email_verification_auto_approves_and_informs_admin(self):
        user = self.create_user("jan@zhr.pl")
        team_request = self.create_existing_request(user, "pending_verification")

        response = self.client.post(
            reverse("api_verify_email"),
            {"user_id": str(user.id), "token": str(user.email_verification_token)},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        team_request.refresh_from_db()
        team_request.team.refresh_from_db()
        user.refresh_from_db()
        self.assertEqual(team_request.status, "approved")
        self.assertTrue(team_request.team.is_verified)
        self.assertEqual(user.function, 4)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["eproba@zhr.pl"])
        self.assertIn("Nie wymaga ręcznej weryfikacji", mail.outbox[0].body)

    def test_explicit_approve_action_persists_and_emails_note(self):
        applicant = self.create_user("applicant@example.com", email_verified=True)
        admin = self.create_user("admin@example.com", is_superuser=True)
        team_request = self.create_existing_request(applicant)
        self.client.force_authenticate(admin)

        response = self.client.post(
            f"/api/team-requests/{team_request.id}/approve/",
            {
                "note": "Dane zostały sprawdzone.",
                "send_email": True,
                "send_note": True,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        team_request.refresh_from_db()
        self.assertEqual(team_request.status, "approved")
        self.assertEqual(team_request.notes, "Dane zostały sprawdzone.")
        self.assertEqual(team_request.accepted_by, admin)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Notatka: Dane zostały sprawdzone.", mail.outbox[0].body)

    def test_generic_update_methods_are_not_available(self):
        applicant = self.create_user("applicant@example.com")
        admin = self.create_user("admin@example.com", is_superuser=True)
        team_request = self.create_existing_request(applicant)
        self.client.force_authenticate(admin)

        for method in (self.client.put, self.client.patch):
            response = method(
                f"/api/team-requests/{team_request.id}/",
                {"status": "approved"},
                format="json",
            )
            self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

    def test_request_verification_requires_email_notification(self):
        applicant = self.create_user("applicant@example.com", email_verified=True)
        admin = self.create_user("admin@example.com", is_superuser=True)
        team_request = self.create_existing_request(applicant)
        self.client.force_authenticate(admin)

        response = self.client.post(
            f"/api/team-requests/{team_request.id}/request-verification/",
            {"send_email": False},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        team_request.refresh_from_db()
        self.assertEqual(team_request.status, "submitted")
        self.assertEqual(len(mail.outbox), 0)

    def test_user_can_fetch_their_latest_request_outcome(self):
        user = self.create_user("jan@zhr.pl")
        team_request = self.create_existing_request(user, "pending_verification")
        self.client.force_authenticate(user)

        response = self.client.get("/api/team-requests/mine/latest/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], str(team_request.id))
        self.assertEqual(response.data["approval_outcome"], "can_auto_approve")

    def test_approval_does_not_change_function_in_another_team(self):
        applicant = self.create_user("applicant@example.com", email_verified=True)
        admin = self.create_user("admin@example.com", is_superuser=True)
        team_request = self.create_existing_request(applicant)
        self.create_existing_request(applicant)  # moves the applicant
        self.client.force_authenticate(admin)

        response = self.client.post(
            f"/api/team-requests/{team_request.id}/approve/",
            {"send_email": False},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "approved")
        applicant.refresh_from_db()
        self.assertEqual(applicant.function, 0)


class PatrolApiTests(APITestCase):
    def setUp(self):
        self.district = District.objects.create(name="Okręg testowy")
        self.patrol = self.create_patrol("1 Testowa Drużyna")
        self.other_patrol = self.create_patrol("2 Testowa Drużyna")
        self.leader = self.create_user("leader", 4)
        self.assistant = self.create_user("assistant", 3)
        self.patrol_leader = self.create_user("patrol-leader", 2)

    def create_patrol(self, team_name):
        team = Team.objects.create(
            name=team_name, short_name=team_name[:4], district=self.district
        )
        return Patrol.objects.create(name="Kadra", team=team)

    def create_user(self, name, function, **kwargs):
        return User.objects.create(
            email=f"{name}@example.com",
            first_name=name,
            function=function,
            **{"patrol": self.patrol, **kwargs},
        )

    def create(self, requester, team):
        self.client.force_authenticate(requester)
        return self.client.post(
            "/api/patrols/", {"name": "Nowy", "team": str(team.id)}, format="json"
        )

    def test_assistant_and_leader_can_create_patrols_in_own_team(self):
        for user in (self.assistant, self.leader):
            with self.subTest(user=user.first_name):
                response = self.create(user, self.patrol.team)
                self.assertEqual(response.status_code, status.HTTP_201_CREATED)
                self.assertEqual(response.data["team"], self.patrol.team.id)

    def test_creating_patrol_requires_function_in_the_same_team(self):
        without_patrol = self.create_user("without-patrol", 4, patrol=None)
        staff = self.create_user("staff", 0, is_staff=True)
        for user, team in (
            (self.patrol_leader, self.patrol.team),
            (without_patrol, self.patrol.team),
            (staff, self.patrol.team),
            (self.assistant, self.other_patrol.team),
            (self.leader, self.other_patrol.team),
        ):
            with self.subTest(user=user.first_name, team=team.name):
                response = self.create(user, team)
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(Patrol.objects.count(), 2)

    def test_patrol_stays_in_its_team(self):
        for user in (self.assistant, self.leader):
            with self.subTest(user=user.first_name):
                self.client.force_authenticate(user)
                response = self.client.patch(
                    f"/api/patrols/{self.patrol.id}/",
                    {"team": str(self.other_patrol.team.id)},
                    format="json",
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("team", response.data)
        team = self.patrol.team
        self.patrol.refresh_from_db()
        self.assertEqual(self.patrol.team, team)

    def test_patrol_can_be_renamed(self):
        self.client.force_authenticate(self.assistant)
        for method, data in (
            (self.client.patch, {"name": "Pierwszy"}),
            (self.client.put, {"name": "Drugi", "team": str(self.patrol.team.id)}),
        ):
            with self.subTest(name=data["name"]):
                response = method(
                    f"/api/patrols/{self.patrol.id}/", data, format="json"
                )
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.patrol.refresh_from_db()
                self.assertEqual(self.patrol.name, data["name"])
