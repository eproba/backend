from rest_framework import status
from rest_framework.test import APITestCase

from apps.teams.models import District, Patrol, Team
from apps.users.models import User
from apps.worksheets.models import Task, Worksheet


class NotesVisibilityTests(APITestCase):
    def setUp(self):
        team = Team.objects.create(
            name="1 Testowa Drużyna",
            short_name="1 TD",
            district=District.objects.create(name="Okręg testowy"),
            organization=0,
        )
        self.patrol = Patrol.objects.create(name="Kadra", team=team)
        self.leader = self.create_user("leader", 4)
        self.assistant = self.create_user("assistant", 3)
        self.supervisor = self.create_user("supervisor", 2)
        self.scout = self.create_user("scout", 0)
        self.worksheet, self.task = self.create_worksheet(self.scout)

    def create_user(self, name, function):
        return User.objects.create(
            email=f"{name}@example.com",
            first_name=name,
            function=function,
            patrol=self.patrol,
        )

    def create_worksheet(self, user):
        worksheet = Worksheet.objects.create(
            user=user, supervisor=self.supervisor, name="Próba", notes="Notatka"
        )
        task = Task.objects.create(
            worksheet=worksheet, task="Zadanie", notes="Notatka do zadania"
        )
        return worksheet, task

    def get_worksheet(self, user, worksheet):
        self.client.force_authenticate(user)
        response = self.client.get(f"/api/worksheets/{worksheet.id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response.data

    def test_owner_does_not_receive_notes(self):
        for owner in (self.scout, self.leader):
            with self.subTest(owner=owner.first_name):
                worksheet, task = self.create_worksheet(owner)
                data = self.get_worksheet(owner, worksheet)
                self.assertNotIn("notes", data)
                self.assertNotIn("notes", data["tasks"][0])

                response = self.client.get("/api/worksheets/?user")
                for item in response.data:
                    self.assertNotIn("notes", item)
                    self.assertNotIn("notes", item["tasks"][0])

                response = self.client.post(
                    f"/api/worksheets/{worksheet.id}/tasks/{task.id}/submit/",
                    {"approver": str(self.supervisor.id)},
                    format="json",
                )
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertNotIn("notes", response.data)

    def test_supervisor_and_leader_receive_notes(self):
        for user in (self.supervisor, self.leader):
            with self.subTest(user=user.first_name):
                data = self.get_worksheet(user, self.worksheet)
                self.assertEqual(data["notes"], "Notatka")
                self.assertEqual(data["tasks"][0]["notes"], "Notatka do zadania")

    def test_other_users_do_not_receive_notes(self):
        data = self.get_worksheet(self.assistant, self.worksheet)

        self.assertNotIn("notes", data)
        self.assertNotIn("notes", data["tasks"][0])

    def test_notes_change_only_through_note_endpoint(self):
        self.client.force_authenticate(self.assistant)
        response = self.client.patch(
            f"/api/worksheets/{self.worksheet.id}/",
            {
                "notes": "Zmiana",
                "tasks": [
                    {"id": str(self.task.id), "task": "Zadanie", "notes": "Zmiana"}
                ],
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.worksheet.refresh_from_db()
        self.task.refresh_from_db()
        self.assertEqual(self.worksheet.notes, "Notatka")
        self.assertEqual(self.task.notes, "Notatka do zadania")

        self.client.force_authenticate(self.supervisor)
        for url in (
            f"/api/worksheets/{self.worksheet.id}/note/",
            f"/api/worksheets/{self.worksheet.id}/tasks/{self.task.id}/note/",
        ):
            with self.subTest(url=url):
                response = self.client.put(url, {"notes": "Nowa"}, format="json")
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertEqual(response.data["notes"], "Nowa")
