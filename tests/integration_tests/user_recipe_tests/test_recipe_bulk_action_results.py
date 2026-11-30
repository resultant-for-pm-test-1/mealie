from collections.abc import Callable, Generator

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
def make_recipes(api_client: TestClient, unique_user: TestUser) -> Generator[Callable[[int], list[dict]]]:
    """Create recipes for the unique user and return them as {slug, name}."""
    database = unique_user.repos
    created: list[dict] = []

    def make(count: int) -> list[dict]:
        recipes: list[dict] = []
        for _ in range(count):
            response = api_client.post(
                api_routes.recipes, json={"name": random_string(length=20)}, headers=unique_user.token
            )
            assert response.status_code == 201
            slug = response.json()
            recipes.append({"slug": slug, "name": database.recipes.get_one(slug).name})  # type: ignore[union-attr]
        created.extend(recipes)
        return recipes

    yield make

    for recipe in created:
        try:
            database.recipes.delete(recipe["slug"])
        except sqlalchemy.exc.NoResultFound:
            pass


@pytest.fixture
def fail_updates_for(monkeypatch: pytest.MonkeyPatch) -> Callable[[list[str]], None]:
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
    assert response.status_code == 200, f"bulk action answered {response.status_code}"
    body = response.json()
    assert body is not None, "bulk action returned no result"
    return body


def _slugs(recipes: list[dict]) -> list[str]:
    return [r["slug"] for r in recipes]


def _failed_slugs(body: dict) -> list[str]:
    return sorted(item["slug"] for item in body["failed"])


def test_bulk_tag_returns_updated_count(api_client: TestClient, unique_user: TestUser, make_recipes):
    """TD1: three editable recipes tagged in one request are reported as three updated and none failed."""
    recipes = make_recipes(3)
    payload = {"recipes": _slugs(recipes), "tags": _tags(unique_user)}

    body = _post(api_client, unique_user, api_routes.recipes_bulk_actions_tag, payload)

    assert body["updated"] == 3
    assert body["failed"] == []


def test_bulk_tag_lists_failed_recipes(api_client: TestClient, unique_user: TestUser, make_recipes, fail_updates_for):
    """TD2: when only the first of four recipes fails to save, only that recipe is listed as failed."""
    recipes = make_recipes(4)
    fail_updates_for([recipes[0]["slug"]])
    payload = {"recipes": _slugs(recipes), "tags": _tags(unique_user)}

    body = _post(api_client, unique_user, api_routes.recipes_bulk_actions_tag, payload)

    assert body["updated"] == 3
    assert _failed_slugs(body) == [recipes[0]["slug"]]
    assert [item["name"] for item in body["failed"]] == [recipes[0]["name"]]


def test_bulk_tag_every_save_fails(api_client: TestClient, unique_user: TestUser, make_recipes, fail_updates_for):
    """TD3: when all five saves fail, zero are reported updated and all five are listed as failed."""
    recipes = make_recipes(5)
    fail_updates_for(_slugs(recipes))
    payload = {"recipes": _slugs(recipes), "tags": _tags(unique_user)}

    body = _post(api_client, unique_user, api_routes.recipes_bulk_actions_tag, payload)

    assert body["updated"] == 0
    assert _failed_slugs(body) == sorted(_slugs(recipes))


def test_bulk_categorize_returns_count_and_failed_list(
    api_client: TestClient, unique_user: TestUser, make_recipes, fail_updates_for
):
    """TD4: categorizing reports the updated count, and lists a recipe whose save fails."""
    recipes = make_recipes(3)
    categories = _categories(unique_user)

    body = _post(
        api_client,
        unique_user,
        api_routes.recipes_bulk_actions_categorize,
        {"recipes": _slugs(recipes), "categories": categories},
    )
    assert body["updated"] == 3
    assert body["failed"] == []

    fail_updates_for([recipes[1]["slug"]])
    body = _post(
        api_client,
        unique_user,
        api_routes.recipes_bulk_actions_categorize,
        {"recipes": _slugs(recipes), "categories": categories},
    )
    assert body["updated"] == 2
    assert _failed_slugs(body) == [recipes[1]["slug"]]


def test_bulk_settings_returns_count_and_failed_list(
    api_client: TestClient, unique_user: TestUser, make_recipes, fail_updates_for
):
    """TD5: changing settings reports the updated count, and two failed saves out of three leave one updated."""
    recipes = make_recipes(3)

    body = _post(
        api_client,
        unique_user,
        api_routes.recipes_bulk_actions_settings,
        {"recipes": _slugs(recipes), "settings": _settings()},
    )
    assert body["updated"] == 3
    assert body["failed"] == []

    fail_updates_for([recipes[0]["slug"], recipes[1]["slug"]])
    body = _post(
        api_client,
        unique_user,
        api_routes.recipes_bulk_actions_settings,
        {"recipes": _slugs(recipes), "settings": _settings()},
    )
    assert body["updated"] == 1
    assert _failed_slugs(body) == sorted([recipes[0]["slug"], recipes[1]["slug"]])


def test_bulk_tag_lists_uneditable_recipe_and_updates_the_rest(
    api_client: TestClient, unique_user: TestUser, h2_user: TestUser, make_recipes
):
    """TD6: a recipe the user cannot edit is listed as failed and the other selected recipes are updated."""
    own = make_recipes(2)
    response = api_client.post(api_routes.recipes, json={"name": random_string(length=20)}, headers=h2_user.token)
    assert response.status_code == 201
    foreign_slug = response.json()
    payload = {"recipes": [*_slugs(own), foreign_slug], "tags": _tags(unique_user)}

    body = _post(api_client, unique_user, api_routes.recipes_bulk_actions_tag, payload)

    assert body["updated"] == 2
    assert _failed_slugs(body) == [foreign_slug]


def test_repeated_bulk_tag_leaves_one_copy_of_the_tag(api_client: TestClient, unique_user: TestUser, make_recipes):
    """TD7: sending the same tag request twice leaves each recipe with the tag once."""
    recipes = make_recipes(3)
    tags = _tags(unique_user)
    payload = {"recipes": _slugs(recipes), "tags": tags}

    first = _post(api_client, unique_user, api_routes.recipes_bulk_actions_tag, payload)
    second = _post(api_client, unique_user, api_routes.recipes_bulk_actions_tag, payload)

    assert first["updated"] == 3
    assert second["updated"] == 3
    for recipe in recipes:
        stored = unique_user.repos.recipes.get_one(recipe["slug"])
        assert stored is not None
        assert [tag.name for tag in stored.tags or []].count(tags[0]["name"]) == 1
