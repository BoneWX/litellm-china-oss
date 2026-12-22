CREATE TABLE "LiteLLM_BudgetNoticeDelivery" (
    "key_hash" TEXT NOT NULL,
    "period_key" TEXT NOT NULL,
    "threshold" TEXT NOT NULL,
    "delivered_at" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "LiteLLM_BudgetNoticeDelivery_pkey" PRIMARY KEY ("key_hash", "period_key", "threshold")
);

CREATE INDEX "LiteLLM_BudgetNoticeDelivery_delivered_at_idx"
    ON "LiteLLM_BudgetNoticeDelivery"("delivered_at");
