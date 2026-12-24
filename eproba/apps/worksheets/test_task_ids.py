import uuid

from django.db import transaction
from rest_framework import status
from rest_framework.test import APITestCase

from apps.teams.models import District, Patrol, Team
from apps.users.models import User
from apps.worksheets.models import Task, Worksheet


class TaskIdTests(APITestCase):
    def setUp(self):
        self.district = District.objects.create(name="Okręg testowy")
        self.patrol = self.create_patrol("1 Testowa Drużyna")
        self.leader = self.create_user("leader", 4, self.patrol)
        self.scout = self.create_user("scout", 0, self.patrol)
        self.other_scout = self.create_user(
            "other-scout", 0, self.create_patrol("2 Testowa Drużyna")
        )
        # The requester, a team member and a member of another team
        self.owners = (self.leader, self.scout, self.other_scout)
        self.client.force_authenticate(self.leader)

    def create_patrol(self, team_name):
        team = Team.objects.create(
            name=team_name,
            short_name=team_name[:4],
            district=self.district,
            organization=0,
        )
        return Patrol.objects.create(name="Kadra", team=team)

    def create_user(self, name, function, patrol):
        return User.objects.create(
            email=f"{name}@example.com",
            first_name=name,
            function=function,
            patrol=patrol,
        )

    def create_task(self, user):
        worksheet = Worksheet.objects.create(user=user, name="Istniejąca próba")
        return Task.objects.create(worksheet=worksheet, task="Istniejące", status=2)

    def assert_unchanged(self, task):
        current = Task.objects.get(id=task.id)
        self.assertEqual(
            (current.worksheet_id, current.task, current.status),
            (task.worksheet_id, "Istniejące", 2),
        )

    def create_worksheet(self, *tasks):
        response = self.client.post(
            "/api/worksheets/", {"name": "Nowa próba", "tasks": tasks}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        return Worksheet.objects.get(id=response.data["id"])

    def test_new_worksheet_does_not_change_existing_tasks(self):
        for owner in self.owners:
            with self.subTest(owner=owner.first_name), transaction.atomic():
                task = self.create_task(owner)
                worksheet = self.create_worksheet({"id": str(task.id), "task": "Nowe"})

                self.assert_unchanged(task)
                self.assertEqual(worksheet.tasks.get().task, "Nowe")

    def test_worksheet_update_does_not_change_tasks_of_other_worksheets(self):
        for owner in self.owners:
            with self.subTest(owner=owner.first_name), transaction.atomic():
                task = self.create_task(owner)
                own_task = self.create_task(self.leader)
                worksheet = own_task.worksheet

                response = self.client.patch(
                    f"/api/worksheets/{worksheet.id}/",
                    {
                        "tasks": [
                            {"id": str(own_task.id), "task": "Zmienione"},
                            {"id": str(task.id), "task": "Nowe"},
                        ]
                    },
                    format="json",
                )

                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assert_unchanged(task)
                self.assertEqual(
                    set(worksheet.tasks.values_list("task", flat=True)),
                    {"Zmienione", "Nowe"},
                )
                self.assertEqual(worksheet.tasks.get(id=own_task.id).task, "Zmienione")

    def test_task_update_does_not_change_id(self):
        for owner in self.owners:
            with self.subTest(owner=owner.first_name), transaction.atomic():
                task = self.create_task(owner)
                own_task = self.create_task(self.leader)

                response = self.client.patch(
                    f"/api/worksheets/{own_task.worksheet_id}/tasks/{own_task.id}/",
                    {"id": str(task.id), "task": "Zmienione"},
                    format="json",
                )

                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assert_unchanged(task)
                own_task.refresh_from_db()
                self.assertEqual(own_task.task, "Zmienione")

    def test_repeated_id_in_one_request_keeps_both_tasks(self):
        task_id = str(uuid.uuid4())
        worksheet = self.create_worksheet(
            {"id": task_id, "task": "Pierwsze"}, {"id": task_id, "task": "Drugie"}
        )

        self.assertEqual(
            set(worksheet.tasks.values_list("task", flat=True)), {"Pierwsze", "Drugie"}
        )

    def test_unused_ids_are_kept(self):
        # The web editor generates ids for new tasks
        first_id, second_id = uuid.uuid4(), uuid.uuid4()
        worksheet = self.create_worksheet({"id": str(first_id), "task": "Pierwsze"})
        self.assertEqual(worksheet.tasks.get().id, first_id)

        response = self.client.patch(
            f"/api/worksheets/{worksheet.id}/",
            {
                "tasks": [
                    {"id": str(first_id), "task": "Pierwsze"},
                    {"id": str(second_id), "task": "Drugie"},
                ]
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            set(worksheet.tasks.values_list("id", flat=True)), {first_id, second_id}
        )
