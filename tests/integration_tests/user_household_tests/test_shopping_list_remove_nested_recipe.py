from fastapi.testclient import TestClient

from mealie.schema.household.group_shopping_list import ShoppingListAddRecipeParamsBulk, ShoppingListOut
from mealie.schema.recipe.recipe import RecipeDraft, RecipeOut
from mealie.schema.recipe.recipe_ingredient import IngredientFoodSave, RecipeIngredient
from tests import utils
from tests.utils import api_routes
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser


def _create_recipe(
    unique_user: TestUser, ingredient_quantity: int, included: RecipeOut | None = None
) -> tuple[RecipeOut, str]:
    """Create a recipe with one food ingredient, and optionally one ingredient that is another recipe"""
    database = unique_user.repos
    food = database.ingredient_foods.create(IngredientFoodSave(name=random_string(10), group_id=unique_user.group_id))
    ingredients = [RecipeIngredient(note=f"ingredient {food.name}", food=food, quantity=ingredient_quantity)]
    if included is not None:
        ingredients.append(RecipeIngredient(note="included recipe", referenced_recipe=included))

    recipe = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=ingredients,
        )
    )
    return recipe, food.name


def _add_recipe(
    api_client: TestClient, unique_user: TestUser, shopping_list: ShoppingListOut, recipe: RecipeOut, quantity: int = 1
):
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify(
            [ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id, recipe_increment_quantity=quantity).model_dump()]
        ),
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)


def _remove_recipe(api_client: TestClient, unique_user: TestUser, shopping_list: ShoppingListOut, recipe: RecipeOut):
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe_recipe_id_delete(shopping_list.id, recipe.id),
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)


def _get_list_items(api_client: TestClient, unique_user: TestUser, shopping_list: ShoppingListOut) -> list[dict]:
    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    return utils.assert_deserialize(response, 200)["listItems"]


def _quantities_by_food(items: list[dict], *food_names: str) -> dict[str, float | None]:
    """The quantity of the item for each food, or None if the list has no such item"""
    quantities: dict[str, float | None] = {}
    for food_name in food_names:
        matches = [item for item in items if food_name in item["note"]]
        assert len(matches) <= 1
        quantities[food_name] = matches[0]["quantity"] if matches else None

    return quantities


def test_shopping_list_remove_recipe_removes_included_recipe_items(
    api_client: TestClient, unique_user: TestUser, shopping_list: ShoppingListOut
):
    recipe_b, food_b = _create_recipe(unique_user, 2)
    recipe_a, food_a = _create_recipe(unique_user, 3, included=recipe_b)

    _add_recipe(api_client, unique_user, shopping_list, recipe_a)
    items = _get_list_items(api_client, unique_user, shopping_list)
    assert _quantities_by_food(items, food_a, food_b) == {food_a: 3, food_b: 2}

    _remove_recipe(api_client, unique_user, shopping_list, recipe_a)

    items = _get_list_items(api_client, unique_user, shopping_list)
    assert _quantities_by_food(items, food_a, food_b) == {food_a: None, food_b: None}
    assert items == []


def test_shopping_list_remove_recipe_removes_items_at_every_nesting_depth(
    api_client: TestClient, unique_user: TestUser, shopping_list: ShoppingListOut
):
    recipe_c, food_c = _create_recipe(unique_user, 1)
    recipe_b, food_b = _create_recipe(unique_user, 2, included=recipe_c)
    recipe_a, food_a = _create_recipe(unique_user, 3, included=recipe_b)

    _add_recipe(api_client, unique_user, shopping_list, recipe_a)
    items = _get_list_items(api_client, unique_user, shopping_list)
    assert _quantities_by_food(items, food_a, food_b, food_c) == {food_a: 3, food_b: 2, food_c: 1}

    _remove_recipe(api_client, unique_user, shopping_list, recipe_a)

    items = _get_list_items(api_client, unique_user, shopping_list)
    assert _quantities_by_food(items, food_a, food_b, food_c) == {food_a: None, food_b: None, food_c: None}
    assert items == []


def test_shopping_list_remove_recipe_reduces_included_recipe_items_by_one_serving(
    api_client: TestClient, unique_user: TestUser, shopping_list: ShoppingListOut
):
    recipe_b, food_b = _create_recipe(unique_user, 2)
    recipe_a, food_a = _create_recipe(unique_user, 3, included=recipe_b)

    _add_recipe(api_client, unique_user, shopping_list, recipe_a, quantity=2)
    items = _get_list_items(api_client, unique_user, shopping_list)
    assert _quantities_by_food(items, food_a, food_b) == {food_a: 6, food_b: 4}

    _remove_recipe(api_client, unique_user, shopping_list, recipe_a)

    items = _get_list_items(api_client, unique_user, shopping_list)
    assert _quantities_by_food(items, food_a, food_b) == {food_a: 3, food_b: 2}


def test_shopping_list_remove_recipe_keeps_included_recipe_added_on_its_own(
    api_client: TestClient, unique_user: TestUser, shopping_list: ShoppingListOut
):
    recipe_b, food_b = _create_recipe(unique_user, 2)
    recipe_a, food_a = _create_recipe(unique_user, 3, included=recipe_b)

    _add_recipe(api_client, unique_user, shopping_list, recipe_b)
    _add_recipe(api_client, unique_user, shopping_list, recipe_a)
    items = _get_list_items(api_client, unique_user, shopping_list)
    assert _quantities_by_food(items, food_a, food_b) == {food_a: 3, food_b: 4}

    _remove_recipe(api_client, unique_user, shopping_list, recipe_a)

    items = _get_list_items(api_client, unique_user, shopping_list)
    assert _quantities_by_food(items, food_a, food_b) == {food_a: None, food_b: 2}


def test_shopping_list_remove_recipe_keeps_checked_included_recipe_item(
    api_client: TestClient, unique_user: TestUser, shopping_list: ShoppingListOut
):
    recipe_b, food_b = _create_recipe(unique_user, 2)
    recipe_a, food_a = _create_recipe(unique_user, 3, included=recipe_b)

    _add_recipe(api_client, unique_user, shopping_list, recipe_a)
    items = _get_list_items(api_client, unique_user, shopping_list)
    checked_item = next(item for item in items if food_b in item["note"])
    checked_item["checked"] = True
    response = api_client.put(
        api_routes.households_shopping_items_item_id(checked_item["id"]),
        json=checked_item,
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    _remove_recipe(api_client, unique_user, shopping_list, recipe_a)

    items = _get_list_items(api_client, unique_user, shopping_list)
    assert [item["id"] for item in items] == [checked_item["id"]]
    assert items[0]["checked"]
    assert items[0]["quantity"] == 2
