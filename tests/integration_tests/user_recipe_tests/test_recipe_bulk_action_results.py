from collections.abc import Generator

import pytest
import sqlalchemy
from fastapi.testclient import TestClient

from mealie.repos.repository_recipes import RepositoryRecipes
from mealie.schema.recipe.recipe_organizers import CategorySave, TagSave
from tests import utils
from tests.utils import api_routes
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser


@pytest.fixture(scope="function")
def three_recipes(api_client: TestClient, unique_user: TestUser) -> Generator[list[dict]]:
    """Three recipes as {slug, name}."""
    database = unique_user.repos
    recipes: list[dict] = []

    for _ in range(3):
        name = random_string(length=20)
        response = api_client.post(api_routes.recipes, json={"name": name}, headers=unique_user.token)
        assert response.status_code == 201
        slug = response.json()
        recipes.append({"slug": slug, "name": database.recipes.get_one(slug).name})  # type: ignore[union-attr]

    yield recipes

    for recipe in recipes:
        try:
            database.recipes.delete(recipe["slug"])
        except sqlalchemy.exc.NoResultFound:
            pass


@pytest.fixture
def fail_updates_for(monkeypatch: pytest.MonkeyPatch):
    """Make the recipe repository's update raise for the given slugs, so a bulk action fails on them."""
    failing: set[str] = set()
    original_update = RepositoryRecipes.update

    def update(self, match_value, new_data):
        if match_value in failing:
            raise RuntimeError(f"induced update failure for {match_value}")
        return original_update(self, match_value, new_data)

    monkeypatch.setattr(RepositoryRecipes, "update", update)

    def set_failing(slugs: list[str]) -> None:
        failing.update(slugs)

    return set_failing


def _tags(unique_user: TestUser) -> list[dict]:
    tag = unique_user.repos.tags.create(TagSave(group_id=unique_user.group_id, name=random_string()))
    return [tag.model_dump()]


def _categories(unique_user: TestUser) -> list[dict]:
    category = unique_user.repos.categories.create(CategorySave(group_id=unique_user.group_id, name=random_string()))
    return [category.model_dump()]


def _settings() -> dict:
    return {
        "public": True,
        "showNutrition": True,
        "showAssets": True,
        "landscapeView": False,
        "disableComments": False,
        "locked": False,
    }


def _post(api_client: TestClient, unique_user: TestUser, route: str, payload: dict) -> dict:
    response = api_client.post(route, json=utils.jsonify(payload), headers=unique_user.token)
    assert response.status_code == 200
    body = response.json()
    assert body is not None, "bulk action returned no result"
    return body


def _failed_slugs(body: dict) -> list[str]:
    return sorted(item["slug"] for item in body["failed"])


# TD-1
def test_bulk_tag_reports_updated_count(api_client: TestClient, unique_user: TestUser, three_recipes, fail_updates_for):
    payload = {"recipes": [r["slug"] for r in three_recipes], "tags": _tags(unique_user)}

    body = _post(api_client, unique_user, api_routes.recipes_bulk_actions_tag, payload)

    assert body["updated"] == 3
    assert body["failed"] == []


# TD-2
def test_bulk_tag_lists_failed_recipes(api_client: TestClient, unique_user: TestUser, three_recipes, fail_updates_for):
    failing = three_recipes[:2]
    fail_updates_for([r["slug"] for r in failing])
    payload = {"recipes": [r["slug"] for r in three_recipes], "tags": _tags(unique_user)}

    body = _post(api_client, unique_user, api_routes.recipes_bulk_actions_tag, payload)

    assert body["updated"] == 1
    assert _failed_slugs(body) == sorted(r["slug"] for r in failing)
    assert sorted(item["name"] for item in body["failed"]) == sorted(r["name"] for r in failing)


# TD-3
def test_bulk_tag_all_failed_reports_zero_updated(
    api_client: TestClient, unique_user: TestUser, three_recipes, fail_updates_for
):
    fail_updates_for([r["slug"] for r in three_recipes])
    payload = {"recipes": [r["slug"] for r in three_recipes], "tags": _tags(unique_user)}

    body = _post(api_client, unique_user, api_routes.recipes_bulk_actions_tag, payload)

    assert body["updated"] == 0
    assert _failed_slugs(body) == sorted(r["slug"] for r in three_recipes)


# TD-4
def test_bulk_categorize_reports_updated_count(
    api_client: TestClient, unique_user: TestUser, three_recipes, fail_updates_for
):
    payload = {"recipes": [r["slug"] for r in three_recipes], "categories": _categories(unique_user)}

    body = _post(api_client, unique_user, api_routes.recipes_bulk_actions_categorize, payload)

    assert body["updated"] == 3
    assert body["failed"] == []


# TD-5
def test_bulk_categorize_lists_failed_recipes(
    api_client: TestClient, unique_user: TestUser, three_recipes, fail_updates_for
):
    fail_updates_for([three_recipes[0]["slug"]])
    payload = {"recipes": [r["slug"] for r in three_recipes], "categories": _categories(unique_user)}

    body = _post(api_client, unique_user, api_routes.recipes_bulk_actions_categorize, payload)

    assert body["updated"] == 2
    assert _failed_slugs(body) == [three_recipes[0]["slug"]]


# TD-6
def test_bulk_settings_reports_updated_count(
    api_client: TestClient, unique_user: TestUser, three_recipes, fail_updates_for
):
    payload = {"recipes": [r["slug"] for r in three_recipes], "settings": _settings()}

    body = _post(api_client, unique_user, api_routes.recipes_bulk_actions_settings, payload)

    assert body["updated"] == 3
    assert body["failed"] == []


# TD-7
def test_bulk_settings_lists_failed_recipes(
    api_client: TestClient, unique_user: TestUser, three_recipes, fail_updates_for
):
    fail_updates_for([three_recipes[2]["slug"]])
    payload = {"recipes": [r["slug"] for r in three_recipes], "settings": _settings()}

    body = _post(api_client, unique_user, api_routes.recipes_bulk_actions_settings, payload)

    assert body["updated"] == 2
    assert _failed_slugs(body) == [three_recipes[2]["slug"]]
