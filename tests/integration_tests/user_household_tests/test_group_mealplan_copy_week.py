from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from uuid import UUID

from fastapi.testclient import TestClient

from mealie.schema.meal_plan.new_meal import PlanEntryCreate
from mealie.schema.recipe.recipe import RecipeDraft
from tests.utils import api_routes
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser

COPY_WEEK_ROUTE = f"{api_routes.households_mealplans}/copy-week"

FIRST_MONDAY = date(2030, 1, 7)


def week_pair(slot: int) -> tuple[date, date]:
    """A source week and the following week, starting on Mondays. Each test uses its own slot because the module's
    users are shared, so no test sees the meals another test planned."""
    source = FIRST_MONDAY + timedelta(weeks=2 * slot)
    return source, source + timedelta(days=7)


def create_recipe(user: TestUser):
    return user.repos.recipes.create(
        RecipeDraft(user_id=user.user_id, group_id=UUID(user.group_id), name=random_string())
    )


def plan_entry(
    api_client: TestClient,
    user: TestUser,
    day: date,
    entry_type: str,
    recipe_id: UUID | None = None,
    title: str = "",
    text: str = "",
    recipe_scale: float = 1.0,
    whole_week: bool = False,
):
    entry = PlanEntryCreate(
        date=day,
        end_date=day + timedelta(days=6) if whole_week else None,
        entry_type=entry_type,  # type: ignore[arg-type]
        recipe_id=recipe_id,
        title=title,
        text=text,
        recipe_scale=recipe_scale,
    ).model_dump(by_alias=True, mode="json")
    response = api_client.post(api_routes.households_mealplans, json=entry, headers=user.token)
    assert response.status_code == 201
    return response.json()


def week_entries(api_client: TestClient, user: TestUser, start: date) -> list[dict]:
    response = api_client.get(
        api_routes.households_mealplans,
        params={
            "page": 1,
            "perPage": -1,
            "start_date": start.isoformat(),
            "end_date": (start + timedelta(days=6)).isoformat(),
            "include_week_entries": True,
        },
        headers=user.token,
    )
    assert response.status_code == 200
    return response.json()["items"]


def copy_week(api_client: TestClient, user: TestUser, source: date, target: date):
    return api_client.post(
        COPY_WEEK_ROUTE,
        json={"sourceStartDate": source.isoformat(), "targetStartDate": target.isoformat()},
        headers=user.token,
    )


def test_copy_day_entries_keeps_weekday_meal_type_recipe_note_and_scale(api_client: TestClient, unique_user: TestUser):
    source_start, target_start = week_pair(0)
    monday_recipe = create_recipe(unique_user)
    wednesday_recipe = create_recipe(unique_user)
    plan_entry(api_client, unique_user, source_start, "dinner", recipe_id=monday_recipe.id)
    plan_entry(
        api_client,
        unique_user,
        source_start + timedelta(days=2),
        "lunch",
        recipe_id=wednesday_recipe.id,
        recipe_scale=2.0,
    )
    plan_entry(
        api_client, unique_user, source_start + timedelta(days=4), "breakfast", title="Pancakes", text="Extra jam"
    )

    response = copy_week(api_client, unique_user, source_start, target_start)
    assert response.status_code == 201

    copies = {(e["date"], e["entryType"]): e for e in week_entries(api_client, unique_user, target_start)}
    monday = copies[(target_start.isoformat(), "dinner")]
    wednesday = copies[((target_start + timedelta(days=2)).isoformat(), "lunch")]
    friday = copies[((target_start + timedelta(days=4)).isoformat(), "breakfast")]

    assert monday["recipeId"] == str(monday_recipe.id)
    assert wednesday["recipeId"] == str(wednesday_recipe.id)
    assert wednesday["recipeScale"] == 2.0
    assert friday["title"] == "Pancakes"
    assert friday["text"] == "Extra jam"
    assert friday["recipeId"] is None
    assert min(e["date"] for e in copies.values()) == target_start.isoformat()


def test_copy_week_entry_covers_whole_target_week_and_keeps_existing_week_entry(
    api_client: TestClient, unique_user: TestUser
):
    source_start, target_start = week_pair(1)
    source_recipe = create_recipe(unique_user)
    existing_recipe = create_recipe(unique_user)
    plan_entry(api_client, unique_user, source_start, "dinner", recipe_id=source_recipe.id, whole_week=True)
    plan_entry(api_client, unique_user, target_start, "dinner", recipe_id=existing_recipe.id, whole_week=True)

    response = copy_week(api_client, unique_user, source_start, target_start)
    assert response.status_code == 201

    target = week_entries(api_client, unique_user, target_start)
    assert len(target) == 2
    copied = next(e for e in target if e["recipeId"] == str(source_recipe.id))
    assert copied["date"] == target_start.isoformat()
    assert copied["endDate"] == (target_start + timedelta(days=6)).isoformat()
    assert any(e["recipeId"] == str(existing_recipe.id) for e in target)


def test_copy_keeps_existing_target_meals_and_leaves_source_unchanged(api_client: TestClient, unique_user: TestUser):
    source_start, target_start = week_pair(2)
    source_recipe = create_recipe(unique_user)
    existing_recipe = create_recipe(unique_user)
    plan_entry(api_client, unique_user, source_start, "dinner", recipe_id=source_recipe.id)
    plan_entry(api_client, unique_user, target_start, "dinner", recipe_id=existing_recipe.id)
    source_before = week_entries(api_client, unique_user, source_start)

    response = copy_week(api_client, unique_user, source_start, target_start)
    assert response.status_code == 201

    monday_dinners = [
        e for e in week_entries(api_client, unique_user, target_start) if e["date"] == target_start.isoformat()
    ]
    assert {e["recipeId"] for e in monday_dinners} == {str(source_recipe.id), str(existing_recipe.id)}
    assert week_entries(api_client, unique_user, source_start) == source_before


def test_copy_of_empty_week_is_refused_and_adds_nothing(api_client: TestClient, unique_user: TestUser):
    source_start, target_start = week_pair(3)
    existing_recipe = create_recipe(unique_user)
    plan_entry(api_client, unique_user, target_start, "dinner", recipe_id=existing_recipe.id)
    target_before = week_entries(api_client, unique_user, target_start)

    response = copy_week(api_client, unique_user, source_start, target_start)

    assert response.status_code == 400
    assert "nothing to copy" in response.text.lower()
    assert week_entries(api_client, unique_user, target_start) == target_before


def test_copy_to_same_start_date_is_refused(api_client: TestClient, unique_user: TestUser):
    source_start, target_start = week_pair(4)
    recipe = create_recipe(unique_user)
    plan_entry(api_client, unique_user, source_start, "dinner", recipe_id=recipe.id)
    before = week_entries(api_client, unique_user, source_start)

    response = copy_week(api_client, unique_user, source_start, source_start)

    assert response.status_code in (400, 422)
    assert "must differ" in response.text.lower()
    assert week_entries(api_client, unique_user, source_start) == before


def test_copy_changes_only_the_callers_household(api_client: TestClient, unique_user: TestUser, h2_user: TestUser):
    source_start, target_start = week_pair(5)
    own_recipe = create_recipe(unique_user)
    other_recipe = create_recipe(h2_user)
    plan_entry(api_client, unique_user, source_start, "dinner", recipe_id=own_recipe.id)
    plan_entry(api_client, h2_user, source_start, "lunch", recipe_id=other_recipe.id)
    other_source_before = week_entries(api_client, h2_user, source_start)
    other_target_before = week_entries(api_client, h2_user, target_start)

    response = copy_week(api_client, unique_user, source_start, target_start)
    assert response.status_code == 201

    own_target = week_entries(api_client, unique_user, target_start)
    assert [e["recipeId"] for e in own_target] == [str(own_recipe.id)]
    assert week_entries(api_client, h2_user, source_start) == other_source_before
    assert week_entries(api_client, h2_user, target_start) == other_target_before


def test_copy_leaves_shopping_lists_unchanged(api_client: TestClient, unique_user: TestUser):
    source_start, target_start = week_pair(6)
    recipe = create_recipe(unique_user)
    plan_entry(api_client, unique_user, source_start, "dinner", recipe_id=recipe.id)
    created = api_client.post(
        api_routes.households_shopping_lists, json={"name": random_string()}, headers=unique_user.token
    )
    assert created.status_code == 201
    list_url = f"{api_routes.households_shopping_lists}/{created.json()['id']}"
    before = api_client.get(list_url, headers=unique_user.token).json()

    response = copy_week(api_client, unique_user, source_start, target_start)
    assert response.status_code == 201

    assert api_client.get(list_url, headers=unique_user.token).json() == before


def test_repeated_copy_request_adds_one_copy_of_each_meal(api_client: TestClient, unique_user: TestUser):
    source_start, target_start = week_pair(7)
    for offset, entry_type in enumerate(["breakfast", "lunch", "dinner"]):
        plan_entry(
            api_client,
            unique_user,
            source_start + timedelta(days=offset),
            entry_type,
            recipe_id=create_recipe(unique_user).id,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(copy_week, api_client, unique_user, source_start, target_start) for _ in range(2)]
        statuses = [f.result().status_code for f in futures]

    assert all(status in (200, 201) for status in statuses)
    assert len(week_entries(api_client, unique_user, target_start)) == 3


def test_copy_across_year_end_keeps_each_weekday(api_client: TestClient, unique_user: TestUser):
    source_start = date(2026, 12, 28)  # a Monday, the week runs into January
    target_start = date(2027, 1, 4)  # the following Monday
    for offset in range(7):
        plan_entry(
            api_client,
            unique_user,
            source_start + timedelta(days=offset),
            "dinner",
            recipe_id=create_recipe(unique_user).id,
        )
    source = week_entries(api_client, unique_user, source_start)

    response = copy_week(api_client, unique_user, source_start, target_start)
    assert response.status_code == 201

    target = week_entries(api_client, unique_user, target_start)
    assert len(target) == 7
    source_by_recipe = {e["recipeId"]: date.fromisoformat(e["date"]) for e in source}
    for copy in target:
        assert date.fromisoformat(copy["date"]).weekday() == source_by_recipe[copy["recipeId"]].weekday()
