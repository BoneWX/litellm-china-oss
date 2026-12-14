import type { ParseKeys, TFunction } from "i18next";

interface ContentCategoryText {
  name: string;
  display_name: string;
  description: string;
}

const categoryKey = (name: string, field: "name" | "description"): ParseKeys =>
  `guardrails.contentFilter.categories.${name}.${field}` as ParseKeys;

export const localizeContentCategoryName = (name: string, fallback: string, t: TFunction): string =>
  t(categoryKey(name, "name"), { defaultValue: fallback });

export const localizeContentCategory = <T extends ContentCategoryText>(
  category: T,
  t: TFunction,
): T => ({
  ...category,
  display_name: t(categoryKey(category.name, "name"), { defaultValue: category.display_name }),
  description: t(categoryKey(category.name, "description"), { defaultValue: category.description }),
});
