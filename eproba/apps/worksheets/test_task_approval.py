from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from apps.teams.models import District, Patrol, Team
from apps.users.models import User
from apps.worksheets.models import Task, Worksheet


class TaskApprovalTests(APITestCase):
    def setUp(self):
        team = Team.objects.create(
            name="1 Testowa Drużyna",
            short_name="1 TD",
            district=District.objects.create(name="Okręg testowy"),
            organization=0,
        )
        self.patrol = Patrol.objects.create(name="Kadra", team=team)
        self.leader = self.create_user("leader", 4)
        self.patrol_leader = self.create_user("patrol-leader", 2)
        self.scout = self.create_user("scout", 0)
        self.supervisor = self.create_user("supervisor", 0)

    def create_user(self, name, function):
        return User.objects.create(
            email=f"{name}@example.com",
            first_name=name,
            function=function,
            patrol=self.patrol,
        )

    def create_worksheet(self, user, **kwargs):
        worksheet = Worksheet.objects.create(user=user, name="Próba", **kwargs)
        return worksheet, Task.objects.create(worksheet=worksheet, task="Zadanie")

    def approved_task_data(self, **data):
        return {
            "task": "Zadanie",
            "status": 2,
            "approver": str(self.leader.id),
            "approval_date": "2026-01-01T12:00:00Z",
            **data,
        }

    def assert_not_approved(self, task):
        self.assertEqual(task.status, 0)
        self.assertIsNone(task.approver)

    def test_new_worksheet_tasks_start_without_approval(self):
        for user, task_data in (
            (self.scout, {"task": "Zadanie", "status": 2}),
            (self.scout, self.approved_task_data()),
            (self.leader, self.approved_task_data()),
        ):
            with self.subTest(user=user.first_name, task_data=task_data):
                self.client.force_authenticate(user)
                response = self.client.post(
                    "/api/worksheets/",
                    {"name": "Próba", "tasks": [task_data]},
                    format="json",
                )

                self.assertEqual(response.status_code, status.HTTP_201_CREATED)
                task = Task.objects.get(worksheet_id=response.data["id"])
                self.assert_not_approved(task)

    def test_worksheet_update_does_not_change_task_approval(self):
        worksheet, task = self.create_worksheet(self.scout)
        self.client.force_authenticate(self.leader)

        response = self.client.patch(
            f"/api/worksheets/{worksheet.id}/",
            {
                "tasks": [
                    {"id": str(task.id), "task": "Zmienione", "status": 2},
                    {"task": "Nowe", "status": 2},
                ]
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        tasks = worksheet.tasks.all()
        self.assertEqual({t.task for t in tasks}, {"Zmienione", "Nowe"})
        for updated_task in tasks:
            self.assert_not_approved(updated_task)

    def test_worksheet_update_keeps_or_clears_existing_approval(self):
        worksheet, kept = self.create_worksheet(self.scout)
        cleared = Task.objects.create(worksheet=worksheet, task="Drugie")
        worksheet.tasks.update(status=2, approver=self.leader)
        self.client.force_authenticate(self.leader)

        # Payload of the web editor
        response = self.client.put(
            f"/api/worksheets/{worksheet.id}/",
            {
                "user_id": str(self.scout.id),
                "name": "Próba",
                "supervisor": "",
                "tasks": [
                    {"id": str(kept.id), "task": "Zmienione"},
                    {"id": str(cleared.id), "task": "Drugie", "clear_status": True},
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        kept.refresh_from_db()
        cleared.refresh_from_db()
        self.assertEqual((kept.task, kept.status), ("Zmienione", 2))
        self.assertEqual(kept.approver, self.leader)
        self.assert_not_approved(cleared)

    def test_task_cannot_be_moved_to_another_worksheet(self):
        worksheet, task = self.create_worksheet(self.scout)
        own_worksheet, _ = self.create_worksheet(self.patrol_leader)
        self.client.force_authenticate(self.patrol_leader)

        response = self.client.patch(
            f"/api/worksheets/{worksheet.id}/tasks/{task.id}/",
            {"status": 2, "worksheet": str(own_worksheet.id)},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        task.refresh_from_db()
        self.assertEqual(task.worksheet, worksheet)
        self.assertEqual(task.status, 2)

    def test_owner_cannot_be_own_supervisor(self):
        self.client.force_authenticate(self.scout)
        for payload in ({}, {"user_id": str(self.scout.id)}):
            with self.subTest(payload=payload):
                response = self.client.post(
                    "/api/worksheets/",
                    {"name": "Próba", "supervisor": str(self.scout.id), **payload},
                    format="json",
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("supervisor", response.data)

        worksheet, _ = self.create_worksheet(self.scout, supervisor=self.supervisor)
        self.client.force_authenticate(self.leader)
        for payload in (
            {"supervisor": str(self.scout.id)},
            {"user_id": str(self.supervisor.id)},
        ):
            with self.subTest(payload=payload):
                response = self.client.patch(
                    f"/api/worksheets/{worksheet.id}/", payload, format="json"
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_owner_set_as_supervisor_cannot_accept_own_task(self):
        worksheet, task = self.create_worksheet(self.scout, supervisor=self.scout)
        self.client.force_authenticate(self.scout)

        response = self.client.post(
            f"/api/worksheets/{worksheet.id}/tasks/{task.id}/accept/"
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        task.refresh_from_db()
        self.assert_not_approved(task)

    def test_supervisor_and_leader_can_accept_tasks(self):
        for user, owner in (
            (self.supervisor, self.scout),
            (self.leader, self.scout),
            (self.leader, self.leader),
        ):
            with self.subTest(user=user.first_name, owner=owner.first_name):
                worksheet, task = self.create_worksheet(
                    owner, supervisor=self.supervisor
                )
                self.client.force_authenticate(user)
                response = self.client.post(
                    f"/api/worksheets/{worksheet.id}/tasks/{task.id}/accept/"
                )
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                task.refresh_from_db()
                self.assertEqual((task.status, task.approver), (2, user))

    def update_task(self, user, task, **data):
        self.client.force_authenticate(user)
        response = self.client.patch(
            f"/api/worksheets/{task.worksheet_id}/tasks/{task.id}/",
            data,
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        task.refresh_from_db()

    def test_task_update_records_the_person_who_decided(self):
        for task_status in (2, 3):
            for approver in ({}, {"approver": str(self.leader.id)}, {"approver": None}):
                with self.subTest(status=task_status, data=approver):
                    _, task = self.create_worksheet(
                        self.scout, supervisor=self.supervisor
                    )
                    started_at = timezone.now()
                    self.update_task(
                        self.supervisor,
                        task,
                        status=task_status,
                        approval_date="2026-01-01T12:00:00Z",
                        **approver,
                    )
                    self.assertEqual(task.status, task_status)
                    self.assertEqual(task.approver, self.supervisor)
                    self.assertGreaterEqual(task.approval_date, started_at)

    def test_task_update_keeps_the_recorded_decision(self):
        approval_date = timezone.now()
        for task_status in (2, 3):
            with self.subTest(status=task_status):
                worksheet, task = self.create_worksheet(
                    self.scout, supervisor=self.supervisor
                )
                worksheet.tasks.update(
                    status=task_status,
                    approver=self.supervisor,
                    approval_date=approval_date,
                )
                self.update_task(
                    self.leader,
                    task,
                    description="Zmienione",
                    approver=str(self.patrol_leader.id),
                    approval_date="2026-01-01T12:00:00Z",
                )
                self.assertEqual(
                    (task.description, task.status), ("Zmienione", task_status)
                )
                self.assertEqual(task.approver, self.supervisor)
                self.assertEqual(task.approval_date, approval_date)

    def test_task_update_can_choose_reviewer_or_clear_status(self):
        _, task = self.create_worksheet(self.scout)

        self.update_task(
            self.leader, task, status=1, approver=str(self.patrol_leader.id)
        )
        self.assertEqual((task.status, task.approver), (1, self.patrol_leader))

        self.update_task(self.leader, task, clear_status=True)
        self.assert_not_approved(task)
