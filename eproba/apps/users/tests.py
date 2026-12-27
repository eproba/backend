from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.teams.models import District, Patrol, Team
from apps.users.models import User


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class TeamMemberManagementTests(APITestCase):
    def setUp(self):
        self.district = District.objects.create(name="Okręg testowy")
        self.patrol = self.create_patrol("1 Testowa Drużyna")
        self.other_patrol = self.create_patrol("2 Testowa Drużyna")
        self.leader = self.create_user("leader", 4)
        self.assistant = self.create_user("assistant", 3)
        self.scout = self.create_user("scout", 0)

    def create_patrol(self, team_name):
        team = Team.objects.create(
            name=team_name,
            short_name=team_name[:4],
            district=self.district,
            organization=0,
        )
        return Patrol.objects.create(name="Kadra", team=team)

    def create_user(self, name, function, patrol=None):
        return User.objects.create(
            email=f"{name}@example.com",
            first_name=name,
            function=function,
            patrol=patrol or self.patrol,
        )

    def update(self, requester, user, **data):
        self.client.force_authenticate(requester)
        response = self.client.patch(f"/api/users/{user.id}/", data, format="json")
        user.refresh_from_db()
        return response

    def create(self, requester, **data):
        self.client.force_authenticate(requester)
        payload = {
            "email": "new@eproba.zhr.pl",
            "first_name": "Nowy",
            "patrol": str(self.patrol.id),
            **data,
        }
        return self.client.post("/api/users/", payload, format="json")

    def test_assistant_cannot_raise_own_function(self):
        for function in (4, 5):
            with self.subTest(function=function):
                response = self.update(
                    self.assistant, self.assistant, function=function
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("function", response.data)
                self.assertEqual(self.assistant.function, 3)

    def test_assistant_cannot_assign_function_above_own(self):
        response = self.update(self.assistant, self.scout, function=4)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.scout.function, 0)

    def test_assistant_can_edit_members_up_to_own_function(self):
        # The web form always sends the function, also when it did not change.
        response = self.update(
            self.assistant, self.assistant, function=3, nickname="Nowy"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.assistant.nickname, "Nowy")

        response = self.update(self.assistant, self.scout, function=3)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.scout.function, 3)

    def test_assistant_can_assign_leader_when_team_has_no_active_leader(self):
        self.leader.is_active = False
        self.leader.save()

        response = self.update(self.assistant, self.assistant, function=4)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.assistant.function, 4)

    def test_assistant_cannot_assign_function_above_leader(self):
        self.leader.is_active = False
        self.leader.save()

        for user, function in ((self.assistant, 3), (self.scout, 0)):
            with self.subTest(user=user.first_name):
                response = self.update(self.assistant, user, function=5)
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("function", response.data)
                self.assertEqual(user.function, function)

    def test_leader_can_assign_functions_up_to_own(self):
        response = self.update(self.leader, self.scout, function=4)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.scout.function, 4)

        for user in (self.leader, self.assistant):
            with self.subTest(user=user.first_name):
                function = user.function
                response = self.update(self.leader, user, function=5)
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("function", response.data)
                self.assertEqual(user.function, function)

    def test_leader_can_edit_member_with_higher_function(self):
        member = self.create_user("member", 5)

        response = self.update(self.leader, member, function=5, nickname="Nowy")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual((member.nickname, member.function), ("Nowy", 5))

    def test_highest_function_can_be_assigned_by_the_same_function(self):
        requester = self.create_user("requester", 5)

        response = self.update(requester, self.scout, function=5)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.scout.function, 5)

    def test_member_cannot_be_moved_to_another_team(self):
        for user in (self.leader, self.scout):
            with self.subTest(user=user.first_name):
                response = self.update(
                    self.leader, user, patrol=str(self.other_patrol.id)
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("patrol", response.data)
                self.assertEqual(user.patrol, self.patrol)

    def test_member_can_change_patrol_and_be_removed_from_team(self):
        patrol = Patrol.objects.create(name="Pierwszy", team=self.patrol.team)

        response = self.update(self.leader, self.scout, patrol=str(patrol.id))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.scout.patrol, patrol)

        response = self.update(self.leader, self.scout, patrol=None)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsNone(self.scout.patrol)

    def test_assistant_cannot_create_user_above_own_function(self):
        response = self.create(self.assistant, function=4)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(User.objects.filter(email="new@eproba.zhr.pl").exists())

    def test_leader_cannot_create_user_above_own_function(self):
        response = self.create(self.leader, function=5)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(User.objects.filter(email="new@eproba.zhr.pl").exists())

    def test_created_users_within_allowed_function(self):
        response = self.create(self.assistant, function=3)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        response = self.create(self.leader, function=4, email="other@eproba.zhr.pl")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)


class SignupPatrolTests(APITestCase):
    def setUp(self):
        district = District.objects.create(name="Okręg testowy")
        self.team, self.other_team = (
            Team.objects.create(name=name, short_name=name[:4], district=district)
            for name in ("1 Testowa Drużyna", "2 Testowa Drużyna")
        )
        self.patrol = Patrol.objects.create(name="Kadra", team=self.team)
        self.second_patrol = Patrol.objects.create(name="Pierwszy", team=self.team)
        self.other_patrol = Patrol.objects.create(name="Kadra", team=self.other_team)

    def create_user(self, patrol):
        user = User.objects.create(
            email="member@example.com", first_name="Jan", function=4, patrol=patrol
        )
        self.client.force_login(user)
        return user

    def finish_signup(self, patrol):
        return self.client.post(
            f"{reverse('finish_signup')}?patrol={patrol.id}",
            {
                "first_name": "Jan",
                "last_name": "Testowy",
                "gender": 0,
                "terms_of_service": "on",
                "personal_data_processing": "on",
            },
        )

    def test_signup_link_resets_function_when_joining_team(self):
        user = self.create_user(None)

        response = self.client.get(f"{reverse('signup')}?patrol={self.patrol.id}")

        self.assertEqual(response.status_code, status.HTTP_302_FOUND)
        user.refresh_from_db()
        self.assertEqual((user.patrol, user.function), (self.patrol, 0))

    def test_finishing_signup_resets_function_when_changing_team(self):
        user = self.create_user(self.patrol)

        response = self.finish_signup(self.other_patrol)

        self.assertEqual(response.status_code, status.HTTP_302_FOUND)
        user.refresh_from_db()
        self.assertEqual((user.patrol, user.function), (self.other_patrol, 0))

    def test_finishing_signup_keeps_function_within_team(self):
        user = self.create_user(self.patrol)

        response = self.finish_signup(self.second_patrol)

        self.assertEqual(response.status_code, status.HTTP_302_FOUND)
        user.refresh_from_db()
        self.assertEqual((user.patrol, user.function), (self.second_patrol, 4))
