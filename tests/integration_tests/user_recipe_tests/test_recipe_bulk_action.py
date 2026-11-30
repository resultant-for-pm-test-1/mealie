import tempfile
from collections.abc import Generator
from pathlib import Path

import pytest
import sqlalchemy
from fastapi.testclient import TestClient

from mealie.core.dependencies.dependencies import validate_file_token
from mealie.core.exceptions import UnexpectedNone
from mealie.repos.repository_group import RepositoryGroup
from mealie.schema.recipe.recipe_bulk_actions import ExportTypes
from mealie.schema.recipe.recipe_organizers import CategorySave, TagSave
from mealie.services.recipe.recipe_bulk_service import RecipeBulkActionsService
from tests import utils
from tests.utils import api_routes
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser


@pytest.fixture(scope="function")
def ten_slugs(api_client: TestClient, unique_user: TestUser) -> Generator[list[str]]:
    database = unique_user.repos
    slugs: list[str] = []

    for _ in range(10):
        payload = {"name": random_string(length=20)}
        response = api_client.post(api_routes.recipes, json=payload, headers=unique_user.token)
        assert response.status_code == 201

        response_data = response.json()
        slugs.append(response_data)

    yield slugs

    for slug in slugs:
        try:
            database.recipes.delete(slug)
        except sqlalchemy.exc.NoResultFound:
            pass


def test_bulk_tag_recipes(api_client: TestClient, unique_user: TestUser, ten_slugs: list[str]):
    database = unique_user.repos

    # Setup Tags
    tags = []
    for _ in range(3):
        tag_name = random_string()
        tag = database.tags.create(TagSave(group_id=unique_user.group_id, name=tag_name))
        tags.append(tag.model_dump())

    payload = {"recipes": ten_slugs, "tags": tags}

    response = api_client.post(
        api_routes.recipes_bulk_actions_tag, json=utils.jsonify(payload), headers=unique_user.token
    )
    assert response.status_code == 200

    # Validate Recipes are Tagged
    for slug in ten_slugs:
        recipe = database.recipes.get_one(slug)

        for tag in recipe.tags:  # type: ignore
            assert tag.slug in [x["slug"] for x in tags]


def test_bulk_categorize_recipes(
    api_client: TestClient,
    unique_user: TestUser,
    ten_slugs: list[str],
):
    database = unique_user.repos

    # Setup Tags
    categories = []
    for _ in range(3):
        cat_name = random_string()
        cat = database.categories.create(CategorySave(group_id=unique_user.group_id, name=cat_name))
        categories.append(cat.model_dump())

    payload = {"recipes": ten_slugs, "categories": categories}

    response = api_client.post(
        api_routes.recipes_bulk_actions_categorize, json=utils.jsonify(payload), headers=unique_user.token
    )
    assert response.status_code == 200

    # Validate Recipes are Categorized
    for slug in ten_slugs:
        recipe = database.recipes.get_one(slug)

        for cat in recipe.recipe_category:  # type: ignore
            assert cat.slug in [x["slug"] for x in categories]


def test_bulk_delete_recipes(
    api_client: TestClient,
    unique_user: TestUser,
    ten_slugs: list[str],
):
    database = unique_user.repos
    payload = {"recipes": ten_slugs}

    response = api_client.post(api_routes.recipes_bulk_actions_delete, json=payload, headers=unique_user.token)
    assert response.status_code == 200

    # Validate Recipes are Tagged
    for slug in ten_slugs:
        recipe = database.recipes.get_one(slug)
        assert recipe is None


def test_bulk_export_recipes(api_client: TestClient, unique_user: TestUser, ten_slugs: list[str]):
    payload = {
        "recipes": ten_slugs,
        "export_type": ExportTypes.JSON.value,
    }

    response = api_client.post(api_routes.recipes_bulk_actions_export, json=payload, headers=unique_user.token)
    assert response.status_code == 202

    # Get All Exports Available
    response = api_client.get(api_routes.recipes_bulk_actions_export, headers=unique_user.token)
    assert response.status_code == 200

    response_data = response.json()
    assert len(response_data) == 1

    export_id = response_data[0]["id"]
    export_path = response_data[0]["path"]

    # Get Export Token
    response = api_client.get(
        f"{api_routes.recipes_bulk_actions_export_export_id_download(export_id)}", headers=unique_user.token
    )
    assert response.status_code == 200

    response_data = response.json()

    assert validate_file_token(response_data["fileToken"]) == Path(export_path)

    # Use Export Token to download export
    response = api_client.get(f"/api/utils/download?token={response_data['fileToken']}")

    assert response.status_code == 200

    # Smoke Test to check that a file was downloaded
    assert response.headers["Content-Type"] == "application/octet-stream"
    assert len(response.content) > 0

    # Purge Export
    response = api_client.delete(api_routes.recipes_bulk_actions_export_purge, headers=unique_user.token)
    assert response.status_code == 200

    # Validate Export was purged
    response = api_client.get(api_routes.recipes_bulk_actions_export, headers=unique_user.token)
    assert response.status_code == 200

    response_data = response.json()
    assert len(response_data) == 0


def _purge_service(user: TestUser) -> RecipeBulkActionsService:
    group = user.repos.groups.get_one(user.group_id)
    assert group
    private_user = user.repos.users.get_one(user.user_id)
    assert private_user
    return RecipeBulkActionsService(user.repos, private_user, group)


def _create_exports(user: TestUser, count: int) -> list[Path]:
    service = _purge_service(user)
    for _ in range(count):
        with tempfile.NamedTemporaryFile() as tmpfile:
            service.export_recipes(Path(tmpfile.name), [])

    paths = [Path(export.path) for export in service.get_exports()]
    assert len(paths) == count
    return paths


def test_purge_exports_reports_number_deleted(api_client: TestClient, unique_user_fn_scoped: TestUser):
    paths = _create_exports(unique_user_fn_scoped, 3)

    response = api_client.delete(api_routes.recipes_bulk_actions_export_purge, headers=unique_user_fn_scoped.token)

    assert response.status_code == 200
    assert response.json()["message"] == "3 exports deleted"
    assert not any(path.exists() for path in paths)


def test_purge_exports_reports_zero_when_no_exports(api_client: TestClient, unique_user_fn_scoped: TestUser):
    response = api_client.delete(api_routes.recipes_bulk_actions_export_purge, headers=unique_user_fn_scoped.token)

    assert response.status_code == 200
    assert response.json()["message"] == "0 exports deleted"


def test_purge_exports_reports_failure_without_count_when_group_not_found(
    api_client: TestClient, unique_user_fn_scoped: TestUser, monkeypatch: pytest.MonkeyPatch
):
    _create_exports(unique_user_fn_scoped, 2)

    # The group lookup that purge_exports makes after listing the exports finds nothing.
    listed = {"done": False}
    original_get_exports = RecipeBulkActionsService.get_exports
    original_get_one = RepositoryGroup.get_one

    def get_exports_then_flag(self: RecipeBulkActionsService):
        exports = original_get_exports(self)
        listed["done"] = True
        return exports

    def get_one_missing_after_listing(self: RepositoryGroup, *args, **kwargs):
        if listed["done"]:
            return None
        return original_get_one(self, *args, **kwargs)

    monkeypatch.setattr(RecipeBulkActionsService, "get_exports", get_exports_then_flag)
    monkeypatch.setattr(RepositoryGroup, "get_one", get_one_missing_after_listing)

    # The test client re-raises the server error, so the failure is the existing UnexpectedNone,
    # raised instead of a response that carries a count.
    with pytest.raises(UnexpectedNone, match="no group found"):
        api_client.delete(api_routes.recipes_bulk_actions_export_purge, headers=unique_user_fn_scoped.token)


def test_purge_exports_does_not_count_export_removed_by_another_purge(
    api_client: TestClient, unique_user_fn_scoped: TestUser, monkeypatch: pytest.MonkeyPatch
):
    paths = _create_exports(unique_user_fn_scoped, 3)
    original_get_exports = RecipeBulkActionsService.get_exports

    def get_exports_then_other_purge_removes_a_file(self: RecipeBulkActionsService):
        exports = original_get_exports(self)
        paths[0].unlink()  # another purge deletes this export's file after this purge listed it
        return exports

    monkeypatch.setattr(RecipeBulkActionsService, "get_exports", get_exports_then_other_purge_removes_a_file)

    response = api_client.delete(api_routes.recipes_bulk_actions_export_purge, headers=unique_user_fn_scoped.token)

    assert response.status_code == 200
    assert response.json()["message"] == "2 exports deleted"


def test_purge_exports_reports_zero_when_every_delete_fails(
    api_client: TestClient, unique_user_fn_scoped: TestUser, monkeypatch: pytest.MonkeyPatch
):
    _create_exports(unique_user_fn_scoped, 2)

    def failing_delete(*args, **kwargs):
        raise RuntimeError("delete failed")

    monkeypatch.setattr(type(unique_user_fn_scoped.repos.group_exports), "delete", failing_delete)

    response = api_client.delete(api_routes.recipes_bulk_actions_export_purge, headers=unique_user_fn_scoped.token)

    assert response.status_code == 200
    assert response.json()["message"] == "0 exports deleted"
