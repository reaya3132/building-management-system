"""Creating a task together with its checklist items (POST /tasks/)."""
from __future__ import annotations

import pytest
from httpx import AsyncClient

from backend.models.user import User


async def _create(test_client: AsyncClient, token: str, user: User, **extra) -> dict:
    response = await test_client.post(
        "/api/v1/tasks/",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": "With checklist", "assigned_to_user_id": user.id, **extra},
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


@pytest.mark.api
@pytest.mark.asyncio
class TestCreateTaskWithChecklist:
    async def test_items_are_created_in_order(
        self, test_client: AsyncClient, admin_token: str, admin_user: User
    ):
        task = await _create(
            test_client, admin_token, admin_user, checklist_items=["first", "second", "third"]
        )
        response = await test_client.get(
            f"/api/v1/tasks/{task['id']}/checklist",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert response.status_code == 200
        items = response.json()
        assert [i["text"] for i in items] == ["first", "second", "third"]
        assert [i["sort_order"] for i in items] == [0, 1, 2]
        assert all(i["is_completed"] is False for i in items)

    async def test_blank_items_are_ignored_and_text_is_trimmed(
        self, test_client: AsyncClient, admin_token: str, admin_user: User
    ):
        task = await _create(
            test_client, admin_token, admin_user, checklist_items=["  a  ", "", "   ", "b"]
        )
        response = await test_client.get(
            f"/api/v1/tasks/{task['id']}/checklist",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert [i["text"] for i in response.json()] == ["a", "b"]

    async def test_omitting_items_still_works(
        self, test_client: AsyncClient, admin_token: str, admin_user: User
    ):
        task = await _create(test_client, admin_token, admin_user)
        response = await test_client.get(
            f"/api/v1/tasks/{task['id']}/checklist",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert response.json() == []
