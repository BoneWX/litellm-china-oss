CREATE TABLE "LiteLLM_PolicyTemplateTable" (
    "template_id" TEXT NOT NULL,
    "template_name" TEXT NOT NULL,
    "description" TEXT,
    "tags" TEXT[] DEFAULT ARRAY[]::TEXT[],
    "example_sentences" TEXT[] DEFAULT ARRAY[]::TEXT[],
    "definition" JSONB NOT NULL,
    "schema_version" INTEGER NOT NULL DEFAULT 1,
    "created_by" TEXT,
    "updated_by" TEXT,
    "created_at" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updated_at" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "LiteLLM_PolicyTemplateTable_pkey" PRIMARY KEY ("template_id")
);

CREATE UNIQUE INDEX "LiteLLM_PolicyTemplateTable_template_name_key"
ON "LiteLLM_PolicyTemplateTable"("template_name");
