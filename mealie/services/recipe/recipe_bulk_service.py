from pathlib import Path

from pydantic import UUID4

from mealie.core.exceptions import NoEntryFound, UnexpectedNone
from mealie.repos.repository_factory import AllRepositories
from mealie.schema.group.group_exports import GroupDataExport
from mealie.schema.recipe import RecipeOut
from mealie.schema.recipe.recipe_bulk_actions import BulkActionFailure, BulkActionResult
from mealie.schema.recipe.recipe_organizers import CategoryDraft, TagDraft
from mealie.schema.recipe.recipe_settings import RecipeSettings
from mealie.schema.response.pagination import PaginationQuery
from mealie.schema.user.user import GroupOut, PrivateUser
from mealie.services._base_service import BaseService
from mealie.services.exporter import Exporter, RecipeExporter


class RecipeBulkActionsService(BaseService):
    def __init__(self, repos: AllRepositories, user: PrivateUser, group: GroupOut):
        self.repos = repos
        self.user = user
        self.group = group
        super().__init__()

    def export_recipes(self, temp_path: Path, slugs: list[str]) -> None:
        recipe_exporter = RecipeExporter(self.repos, self.group.id, slugs)
        exporter = Exporter(self.group.id, temp_path, [recipe_exporter])

        exporter.run(self.repos)

    def get_exports(self) -> list[GroupDataExport]:
        exports_page = self.repos.group_exports.page_all(PaginationQuery(per_page=-1))
        return exports_page.items

    def get_export(self, id: UUID4) -> GroupDataExport | None:
        return self.repos.group_exports.get_one(id)

    def purge_exports(self) -> int:
        all_exports = self.get_exports()

        exports_deleted = 0
        for export in all_exports:
            try:
                Path(export.path).unlink(missing_ok=True)
                self.repos.group_exports.delete(export.id)
                exports_deleted += 1
            except Exception as e:
                self.logger.error(f"Failed to delete export {export.id}")
                self.logger.error(e)

        group = self.repos.groups.get_one(self.group.id)

        if group is None:
            raise UnexpectedNone("Failed to purge exports for group, no group found")

        for match in group.directory.glob("**/export/*zip"):
            if match.is_file():
                match.unlink()
                exports_deleted += 1

        return exports_deleted

    def _get_recipes(
        self, slugs: list[str], blocked: set[str] | None = None
    ) -> tuple[list[RecipeOut], list[BulkActionFailure]]:
        """
        Look up every recipe before any write, so a missing slug changes nothing.

        Recipes in `blocked` (ones the user cannot edit) are not returned for editing; they come back as failures.
        """
        recipes: list[RecipeOut] = []
        failed: list[BulkActionFailure] = []
        missing: list[str] = []
        for slug in slugs:
            recipe = self.repos.recipes.get_one(slug)
            if blocked and slug in blocked:
                failed.append(BulkActionFailure(slug=slug, name=(recipe.name if recipe else None) or slug))
            elif recipe is None:
                missing.append(slug)
            else:
                recipes.append(recipe)

        if missing:
            raise NoEntryFound(f"Recipes not found: {', '.join(missing)}")

        return recipes, failed

    @staticmethod
    def _failure(recipe: RecipeOut) -> BulkActionFailure:
        return BulkActionFailure(slug=recipe.slug, name=recipe.name or recipe.slug)

    def set_settings(
        self, recipes: list[str], settings: RecipeSettings, blocked: set[str] | None = None
    ) -> BulkActionResult:
        recipe_list, failed = self._get_recipes(recipes, blocked)
        result = BulkActionResult(failed=failed)
        for recipe in recipe_list:
            if recipe.settings is None:
                raise UnexpectedNone(f"Failed to set settings for recipe {recipe.slug}, no settings found")

            settings.locked = recipe.settings.locked
            recipe.settings = settings

            try:
                self.repos.recipes.update(recipe.slug, recipe)
                result.updated += 1
            except Exception as e:
                self.logger.error(f"Failed to set settings for recipe {recipe.slug}")
                self.logger.error(e)
                result.failed.append(self._failure(recipe))

        return result

    def assign_tags(
        self, recipes: list[str], tags: list[TagDraft], blocked: set[str] | None = None
    ) -> BulkActionResult:
        recipe_list, failed = self._get_recipes(recipes, blocked)
        result = BulkActionResult(failed=failed)
        for recipe in recipe_list:
            data = recipe.model_dump()
            present = {(tag["id"] or tag["name"]) for tag in data["tags"]}
            for tag in tags:
                key = tag.id or tag.name
                if key not in present:
                    present.add(key)
                    data["tags"].append(tag.model_dump())

            try:
                self.repos.recipes.update(recipe.slug, data)
                result.updated += 1
            except Exception as e:
                self.logger.error(f"Failed to tag recipe {recipe.slug}")
                self.logger.error(e)
                result.failed.append(self._failure(recipe))

        return result

    def assign_categories(
        self, recipes: list[str], categories: list[CategoryDraft], blocked: set[str] | None = None
    ) -> BulkActionResult:
        recipe_list, failed = self._get_recipes(recipes, blocked)
        result = BulkActionResult(failed=failed)
        for recipe in recipe_list:
            data = recipe.model_dump()
            data["recipe_category"] += [category.model_dump() for category in categories]

            try:
                self.repos.recipes.update(recipe.slug, data)
                result.updated += 1
            except Exception as e:
                self.logger.error(f"Failed to categorize recipe {recipe.slug}")
                self.logger.error(e)
                result.failed.append(self._failure(recipe))

        return result
