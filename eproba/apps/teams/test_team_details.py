from rest_framework import status
from rest_framework.test import APITestCase

from apps.teams.models import District, Patrol, Team
from apps.users.models import User


class TeamDetailsTests(APITestCase):
    def setUp(self):
        self.team = Team.objects.create(
            name="1 Testowa Drużyna",
            short_name="1 TD",
            district=District.objects.create(name="Okręg testowy"),
            organization=0,
            is_verified=False,
        )
        self.patrol = Patrol.objects.create(name="Kadra", team=self.team)

    def update_team(self, **user_data):
        user = User.objects.create(
            email="member@example.com", patrol=self.patrol, **user_data
        )
        self.client.force_authenticate(user)
        response = self.client.patch(
            f"/api/teams/{self.team.id}/",
            {
                "name": "Nowa nazwa",
                "short_name": "NN",
                "is_verified": True,
                "organization": 1,
            },
            format="json",
        )
        self.team.refresh_from_db()
        return response

    def test_leader_can_change_only_team_names(self):
        response = self.update_team(function=4)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual((self.team.name, self.team.short_name), ("Nowa nazwa", "NN"))
        self.assertEqual((self.team.is_verified, self.team.organization), (False, 0))
        self.assertEqual(response.data["is_verified"], False)
        self.assertEqual(response.data["organization"], 0)

    def test_staff_leader_can_change_all_team_details(self):
        response = self.update_team(function=4, is_staff=True)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual((self.team.name, self.team.short_name), ("Nowa nazwa", "NN"))
        self.assertEqual((self.team.is_verified, self.team.organization), (True, 1))
