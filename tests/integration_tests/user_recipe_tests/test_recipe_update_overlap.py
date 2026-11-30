"""Overlapping updates to one recipe must leave it with exactly its own ingredients and instructions.

Issue: https://github.com/mealie-recipes/mealie/issues/2808
"""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from httpx import Response

from tests.utils import api_routes
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser

OVERLAPPING_REQUESTS = 10
INGREDIENT_NOTES = ["1 cup rice", "2 eggs"]
INSTRUCTION_TEXTS = ["Cook the rice", "Serve with the eggs"]


def _create_recipe_with_lists(api_client: TestClient, user: TestUser) -> str:
    slug = random_string(10)
    response = api_client.post(api_routes.recipes, json={"name": slug}, headers=user.token)
    assert response.status_code == 201

    seed = {
        "recipeIngredient": [{"note": note} for note in INGREDIENT_NOTES],
        "recipeInstructions": [{"text": text} for text in INSTRUCTION_TEXTS],
    }
    response = api_client.patch(api_routes.recipes_slug(slug), json=seed, headers=user.token)
    assert response.status_code == 200
    return slug


def _get_recipe(api_client: TestClient, user: TestUser, slug: str) -> dict:
    response = api_client.get(api_routes.recipes_slug(slug), headers=user.token)
    assert response.status_code == 200
    return response.json()


def _send_overlapping(request: Callable[[], Response]) -> list[Response]:
    with ThreadPoolExecutor(max_workers=OVERLAPPING_REQUESTS) as executor:
        futures = [executor.submit(request) for _ in range(OVERLAPPING_REQUESTS)]
        return [future.result() for future in futures]


def test_overlapping_patch_updates_keep_own_ingredients_and_instructions(
    api_client: TestClient, unique_user_fn_scoped: TestUser
):
    user = unique_user_fn_scoped
    slug = _create_recipe_with_lists(api_client, user)

    def patch_description() -> Response:
        return api_client.patch(
            api_routes.recipes_slug(slug), json={"description": random_string()}, headers=user.token
        )

    responses = _send_overlapping(patch_description)

    assert [response.status_code for response in responses] == [200] * OVERLAPPING_REQUESTS
    recipe = _get_recipe(api_client, user, slug)
    assert [ingredient["note"] for ingredient in recipe["recipeIngredient"]] == INGREDIENT_NOTES
    assert [instruction["text"] for instruction in recipe["recipeInstructions"]] == INSTRUCTION_TEXTS


def test_overlapping_full_saves_keep_own_ingredients_and_instructions(
    api_client: TestClient, unique_user_fn_scoped: TestUser
):
    user = unique_user_fn_scoped
    slug = _create_recipe_with_lists(api_client, user)
    saved = _get_recipe(api_client, user, slug)

    def save_full_recipe() -> Response:
        body = {**saved, "description": random_string()}
        return api_client.put(api_routes.recipes_slug(slug), json=body, headers=user.token)

    responses = _send_overlapping(save_full_recipe)

    assert [response.status_code for response in responses] == [200] * OVERLAPPING_REQUESTS
    recipe = _get_recipe(api_client, user, slug)
    assert [ingredient["note"] for ingredient in recipe["recipeIngredient"]] == INGREDIENT_NOTES
    assert [instruction["text"] for instruction in recipe["recipeInstructions"]] == INSTRUCTION_TEXTS


def test_updates_that_do_not_overlap_still_replace_the_lists(api_client: TestClient, unique_user_fn_scoped: TestUser):
    user = unique_user_fn_scoped
    slug = _create_recipe_with_lists(api_client, user)

    replacement = {"recipeIngredient": [{"note": "1 lemon"}], "recipeInstructions": [{"text": "Squeeze"}]}
    response = api_client.patch(api_routes.recipes_slug(slug), json=replacement, headers=user.token)

    assert response.status_code == 200
    recipe = _get_recipe(api_client, user, slug)
    assert [ingredient["note"] for ingredient in recipe["recipeIngredient"]] == ["1 lemon"]
    assert [instruction["text"] for instruction in recipe["recipeInstructions"]] == ["Squeeze"]
