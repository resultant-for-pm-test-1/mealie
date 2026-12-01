import json
from functools import lru_cache
from pathlib import Path
from uuid import UUID

from pydantic import UUID4

from mealie.core import exceptions
from mealie.repos.all_repositories import get_repositories
from mealie.repos.repository_factory import AllRepositories
from mealie.schema.household import HouseholdCreate, HouseholdRecipeSummary
from mealie.schema.household.household import HouseholdRecipeCreate, HouseholdRecipeUpdate
from mealie.schema.household.household_preferences import HouseholdPreferencesCreate, HouseholdPreferencesSave
from mealie.schema.household.household_statistics import HouseholdStatistics
from mealie.schema.recipe.recipe import RecipeOut
from mealie.schema.recipe.recipe_timeline_events import RecipeTimelineEventOut, TimelineEventType
from mealie.schema.response.pagination import PaginationQuery
from mealie.services._base_service import BaseService

MEAL_PLAN_MADE_SUBJECT_PREFIX = "recipe.made-this-"
MADE_THIS_SUBJECT_DEFAULT = "{user} made this"
FRONTEND_LANG_DIR = Path(__file__).resolve().parents[3] / "frontend" / "app" / "lang" / "messages"


@lru_cache(maxsize=1)
def _made_this_templates() -> tuple[str, ...]:
    """The "I Made This" subject in every language the frontend ships; the frontend stores it translated"""
    templates = {MADE_THIS_SUBJECT_DEFAULT}
    for lang_file in FRONTEND_LANG_DIR.glob("*.json"):
        try:
            template = json.loads(lang_file.read_text(encoding="utf-8"))["recipe"]["user-made-this"]
        except OSError, ValueError, KeyError, TypeError:
            continue
        if isinstance(template, str):
            templates.add(template)
    return tuple(templates)


class HouseholdService(BaseService):
    def __init__(self, group_id: UUID4, household_id: UUID4, repos: AllRepositories):
        self.group_id = group_id
        self.household_id = household_id
        self.repos = repos
        super().__init__()

    def _get_recipe(self, recipe_slug: str | UUID) -> RecipeOut | None:
        key = "id"
        if not isinstance(recipe_slug, UUID):
            try:
                UUID(recipe_slug)
            except ValueError:
                key = "slug"

        cross_household_recipes = get_repositories(
            self.repos.session, group_id=self.group_id, household_id=None
        ).recipes
        return cross_household_recipes.get_one(recipe_slug, key)

    @staticmethod
    def create_household(
        repos: AllRepositories, h_base: HouseholdCreate, prefs: HouseholdPreferencesCreate | None = None
    ):
        new_household = repos.households.create(h_base)
        if prefs is None:
            group = repos.groups.get_one(new_household.group_id)
            if group and group.preferences:
                prefs = HouseholdPreferencesCreate(
                    private_household=group.preferences.private_group,
                    recipe_public=not group.preferences.private_group,
                )
            else:
                prefs = HouseholdPreferencesCreate()
        save_prefs = prefs.cast(HouseholdPreferencesSave, household_id=new_household.id)

        household_repos = get_repositories(
            repos.session, group_id=new_household.group_id, household_id=new_household.id
        )
        household_repos.household_preferences.create(save_prefs)
        return new_household

    def calculate_statistics(
        self, group_id: UUID4 | None = None, household_id: UUID4 | None = None
    ) -> HouseholdStatistics:
        """
        calculate_statistics calculates the statistics for the group and returns
        a HouseholdStatistics object.
        """
        group_id = group_id or self.group_id
        household_id = household_id or self.household_id

        return self.repos.households.statistics(group_id, household_id)

    def get_household_recipe(self, recipe_slug: str) -> HouseholdRecipeSummary | None:
        """Returns recipe data for the current household"""
        recipe = self._get_recipe(recipe_slug)
        if not recipe:
            return None

        household_recipe_out = self.repos.household_recipes.get_by_recipe(recipe.id)
        if household_recipe_out:
            return household_recipe_out.cast(HouseholdRecipeSummary)
        else:
            return HouseholdRecipeSummary(recipe_id=recipe.id)

    def set_household_recipe(self, recipe_slug: str | UUID, data: HouseholdRecipeUpdate) -> HouseholdRecipeSummary:
        """Sets the household's recipe data"""
        recipe = self._get_recipe(recipe_slug)
        if not recipe:
            raise exceptions.NoEntryFound("Recipe not found.")

        existing_household_recipe = self.repos.household_recipes.get_by_recipe(recipe.id)

        if existing_household_recipe:
            updated_data = existing_household_recipe.cast(HouseholdRecipeUpdate, **data.model_dump())
            household_recipe_out = self.repos.household_recipes.patch(existing_household_recipe.id, updated_data)
        else:
            create_data = HouseholdRecipeCreate(
                household_id=self.household_id, recipe_id=recipe.id, **data.model_dump()
            )
            household_recipe_out = self.repos.household_recipes.create(create_data)

        return household_recipe_out.cast(HouseholdRecipeSummary)

    def is_made_event(self, event: RecipeTimelineEventOut, owner_full_name: str) -> bool:
        """Whether a timeline event recorded the recipe being made (meal plan or "I Made This")"""
        if event.event_type == TimelineEventType.info.value:
            return event.subject.startswith(MEAL_PLAN_MADE_SUBJECT_PREFIX) and "|" in event.subject
        if event.event_type == TimelineEventType.comment.value:
            return any(event.subject == template.format(user=owner_full_name) for template in _made_this_templates())
        return False

    def recalculate_last_made(self, recipe_id: UUID4) -> HouseholdRecipeSummary | None:
        """Sets the household's last made date from the made events its members recorded for the recipe"""
        recipe = self._get_recipe(recipe_id)
        if not recipe:
            return None

        members = self.repos.users.page_all(
            PaginationQuery(page=1, per_page=-1, query_filter=f'household_id = "{self.household_id}"')
        ).items
        member_names = {member.id: member.full_name or "" for member in members}

        events = self.repos.recipe_timeline_events.page_all(
            PaginationQuery(page=1, per_page=-1, query_filter=f'recipe_id = "{recipe.id}"')
        ).items
        made_times = [
            event.timestamp
            for event in events
            if event.user_id in member_names and self.is_made_event(event, member_names[event.user_id])
        ]
        last_made = max(made_times) if made_times else None

        if last_made is None and not self.repos.household_recipes.get_by_recipe(recipe.id):
            return None
        return self.set_household_recipe(recipe.id, HouseholdRecipeUpdate(last_made=last_made))
