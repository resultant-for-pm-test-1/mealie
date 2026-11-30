import { BaseAPI } from "../base/base-clients";
import type { AssignCategories, AssignSettings, AssignTags, DeleteRecipes, ExportRecipes } from "~/lib/api/types/recipe";
import type { GroupDataExport } from "~/lib/api/types/group";

// Many bulk actions return nothing

type BulkActionResponse = object;

export interface BulkActionFailure {
  slug: string;
  name: string;
}

// Bulk tag, categorize and settings actions report how many recipes were updated and which failed
export interface BulkActionResult {
  updated?: number;
  failed?: BulkActionFailure[];
}

const prefix = "/api";

const routes = {
  bulkExport: prefix + "/recipes/bulk-actions/export",
  purgeExports: prefix + "/recipes/bulk-actions/export/purge",
  bulkCategorize: prefix + "/recipes/bulk-actions/categorize",
  bulkTag: prefix + "/recipes/bulk-actions/tag",
  bulkDelete: prefix + "/recipes/bulk-actions/delete",
  bulkSettings: prefix + "/recipes/bulk-actions/settings",
};

export class BulkActionsAPI extends BaseAPI {
  async bulkExport(payload: ExportRecipes) {
    return await this.requests.post<BulkActionResponse>(routes.bulkExport, payload);
  }

  async bulkCategorize(payload: AssignCategories) {
    return await this.requests.post<BulkActionResult>(routes.bulkCategorize, payload);
  }

  async bulkSetSettings(payload: AssignSettings) {
    return await this.requests.post<BulkActionResult>(routes.bulkSettings, payload);
  }

  async bulkTag(payload: AssignTags) {
    return await this.requests.post<BulkActionResult>(routes.bulkTag, payload);
  }

  async bulkDelete(payload: DeleteRecipes) {
    return await this.requests.post<BulkActionResponse>(routes.bulkDelete, payload);
  }

  async fetchExports() {
    return await this.requests.get<GroupDataExport[]>(routes.bulkExport);
  }

  async purgeExports() {
    return await this.requests.delete<BulkActionResponse>(routes.purgeExports);
  }
}
