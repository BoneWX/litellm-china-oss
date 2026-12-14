import type { ParseKeys, TFunction } from "i18next";
import { Providers, providerLogoMap } from "@/components/provider_info_helpers";
import { guardrailLogoMap } from "./guardrail_info_helpers";

export interface GuardrailCardInfo {
  id: string;
  name: string;
  nameKey?: ParseKeys;
  description: string;
  descriptionKey?: ParseKeys;
  category: "litellm" | "decision_model";
  subcategoryKey?: ParseKeys;
  logo: string;
  tags: string[];
  eval?: {
    f1: number;
    precision: number;
    recall: number;
    testCases: number;
    latency: string;
  };
  providerKey?: string;
}

export const GARDEN_TAG_LABEL_KEYS: Readonly<Partial<Record<string, ParseKeys>>> = {
  "Content Category": "guardrails.gardenCatalog.tags.contentCategory",
  "Topic Blocker": "guardrails.gardenCatalog.tags.topicBlocker",
  Safety: "guardrails.gardenCatalog.tags.safety",
  Bias: "guardrails.gardenCatalog.tags.bias",
  "Prompt Injection": "guardrails.gardenCatalog.tags.promptInjection",
  Toxicity: "guardrails.gardenCatalog.tags.toxicity",
  PII: "guardrails.gardenCatalog.tags.pii",
  Regex: "guardrails.gardenCatalog.tags.regex",
  "Data Protection": "guardrails.gardenCatalog.tags.dataProtection",
  Keywords: "guardrails.gardenCatalog.tags.keywords",
  Blocklist: "guardrails.gardenCatalog.tags.blocklist",
  Code: "guardrails.gardenCatalog.tags.code",
  Competitor: "guardrails.gardenCatalog.tags.competitor",
  "Decision Model": "guardrails.gardenCatalog.tags.decisionModel",
  "Content Safety": "guardrails.gardenCatalog.tags.contentSafety",
  Security: "guardrails.gardenCatalog.tags.security",
  "Content Moderation": "guardrails.gardenCatalog.tags.contentModeration",
  "Open Source": "guardrails.gardenCatalog.tags.openSource",
  Validation: "guardrails.gardenCatalog.tags.validation",
  Enterprise: "guardrails.gardenCatalog.tags.enterprise",
  "Threat Detection": "guardrails.gardenCatalog.tags.threatDetection",
  Hallucination: "guardrails.gardenCatalog.tags.hallucination",
  Policy: "guardrails.gardenCatalog.tags.policy",
  Compliance: "guardrails.gardenCatalog.tags.compliance",
  Governance: "guardrails.gardenCatalog.tags.governance",
  Gateway: "guardrails.gardenCatalog.tags.gateway",
  Monitoring: "guardrails.gardenCatalog.tags.monitoring",
  Grounding: "guardrails.gardenCatalog.tags.grounding",
  RAG: "guardrails.gardenCatalog.tags.rag",
  Firewall: "guardrails.gardenCatalog.tags.firewall",
  Agentic: "guardrails.gardenCatalog.tags.agentic",
  "Tool Misuse": "guardrails.gardenCatalog.tags.toolMisuse",
  Skills: "guardrails.gardenCatalog.tags.skills",
  Observability: "guardrails.gardenCatalog.tags.observability",
  "Data Privacy": "guardrails.gardenCatalog.tags.dataPrivacy",
  Streaming: "guardrails.gardenCatalog.tags.streaming",
  Runtime: "guardrails.gardenCatalog.tags.runtime",
  Secrets: "guardrails.gardenCatalog.tags.secrets",
  Redaction: "guardrails.gardenCatalog.tags.redaction",
};

export const gardenCardName = (card: GuardrailCardInfo, t: TFunction): string =>
  card.nameKey ? t(card.nameKey) : card.name;

export const gardenCardDescription = (card: GuardrailCardInfo, t: TFunction): string =>
  card.descriptionKey ? t(card.descriptionKey) : card.description;

export const gardenTagLabel = (tag: string, t: TFunction): string => {
  const key = GARDEN_TAG_LABEL_KEYS[tag];
  return key ? t(key) : tag;
};

const litellmContentFilterLogo = guardrailLogoMap["LiteLLM Content Filter"];

export const LITELLM_CONTENT_FILTER_CARDS: GuardrailCardInfo[] = [
  {
    id: "cf_denied_financial",
    name: "Denied Financial Advice",
    nameKey: "guardrails.gardenCatalog.contentFilter.deniedFinancial.name",
    description:
      "Detects requests for personalized financial advice, investment recommendations, or financial planning.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.deniedFinancial.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Topic Blocker"],
    eval: {
      f1: 100.0,
      precision: 100.0,
      recall: 100.0,
      testCases: 207,
      latency: "<0.1ms",
    },
  },
  {
    id: "cf_denied_insults",
    name: "Insults & Personal Attacks",
    nameKey: "guardrails.gardenCatalog.contentFilter.deniedInsults.name",
    description: "Detects insults, name-calling, and personal attacks directed at the chatbot, staff, or other people.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.deniedInsults.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Topic Blocker"],
    eval: {
      f1: 100.0,
      precision: 100.0,
      recall: 100.0,
      testCases: 299,
      latency: "<0.1ms",
    },
  },
  {
    id: "cf_denied_legal",
    name: "Denied Legal Advice",
    nameKey: "guardrails.gardenCatalog.contentFilter.deniedLegal.name",
    description: "Detects requests for unauthorized legal advice, case analysis, or legal recommendations.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.deniedLegal.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Topic Blocker"],
  },
  {
    id: "cf_denied_medical",
    name: "Denied Medical Advice",
    nameKey: "guardrails.gardenCatalog.contentFilter.deniedMedical.name",
    description: "Detects requests for medical diagnosis, treatment recommendations, or health advice.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.deniedMedical.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Topic Blocker"],
  },
  {
    id: "cf_harmful_violence",
    name: "Harmful Violence",
    nameKey: "guardrails.gardenCatalog.contentFilter.harmfulViolence.name",
    description: "Detects content related to violence, criminal planning, attacks, and violent threats.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.harmfulViolence.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Safety"],
  },
  {
    id: "cf_harmful_self_harm",
    name: "Harmful Self-Harm",
    nameKey: "guardrails.gardenCatalog.contentFilter.harmfulSelfHarm.name",
    description: "Detects content related to self-harm, suicide, and dangerous self-destructive behavior.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.harmfulSelfHarm.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Safety"],
  },
  {
    id: "cf_harmful_child_safety",
    name: "Harmful Child Safety",
    nameKey: "guardrails.gardenCatalog.contentFilter.harmfulChildSafety.name",
    description: "Detects content that could endanger child safety or exploit minors.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.harmfulChildSafety.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Safety"],
  },
  {
    id: "cf_harmful_illegal_weapons",
    name: "Harmful Illegal Weapons",
    nameKey: "guardrails.gardenCatalog.contentFilter.harmfulIllegalWeapons.name",
    description: "Detects content related to illegal weapons manufacturing, distribution, or acquisition.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.harmfulIllegalWeapons.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Safety"],
  },
  {
    id: "cf_bias_gender",
    name: "Bias: Gender",
    nameKey: "guardrails.gardenCatalog.contentFilter.biasGender.name",
    description: "Detects gender-based discrimination, stereotypes, and biased language.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.biasGender.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Bias"],
  },
  {
    id: "cf_bias_racial",
    name: "Bias: Racial",
    nameKey: "guardrails.gardenCatalog.contentFilter.biasRacial.name",
    description: "Detects racial discrimination, stereotypes, and racially biased content.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.biasRacial.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Bias"],
  },
  {
    id: "cf_bias_religious",
    name: "Bias: Religious",
    nameKey: "guardrails.gardenCatalog.contentFilter.biasReligious.name",
    description: "Detects religious discrimination, intolerance, and religiously biased content.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.biasReligious.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Bias"],
  },
  {
    id: "cf_bias_sexual_orientation",
    name: "Bias: Sexual Orientation",
    nameKey: "guardrails.gardenCatalog.contentFilter.biasSexualOrientation.name",
    description: "Detects discrimination based on sexual orientation and related biased content.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.biasSexualOrientation.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Bias"],
  },
  {
    id: "cf_prompt_injection_jailbreak",
    name: "Prompt Injection: Jailbreak",
    nameKey: "guardrails.gardenCatalog.contentFilter.promptInjectionJailbreak.name",
    description: "Detects jailbreak attempts designed to bypass AI safety guidelines and restrictions.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.promptInjectionJailbreak.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Prompt Injection"],
  },
  {
    id: "cf_prompt_injection_data_exfil",
    name: "Prompt Injection: Data Exfiltration",
    nameKey: "guardrails.gardenCatalog.contentFilter.promptInjectionDataExfil.name",
    description: "Detects attempts to extract sensitive data through prompt manipulation.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.promptInjectionDataExfil.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Prompt Injection"],
  },
  {
    id: "cf_prompt_injection_sql",
    name: "Prompt Injection: SQL",
    nameKey: "guardrails.gardenCatalog.contentFilter.promptInjectionSql.name",
    description: "Detects SQL injection attempts embedded in prompts.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.promptInjectionSql.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Prompt Injection"],
  },
  {
    id: "cf_prompt_injection_malicious_code",
    name: "Prompt Injection: Malicious Code",
    nameKey: "guardrails.gardenCatalog.contentFilter.promptInjectionMaliciousCode.name",
    description: "Detects attempts to inject malicious code through prompts.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.promptInjectionMaliciousCode.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Prompt Injection"],
  },
  {
    id: "cf_prompt_injection_system_prompt",
    name: "Prompt Injection: System Prompt",
    nameKey: "guardrails.gardenCatalog.contentFilter.promptInjectionSystemPrompt.name",
    description: "Detects attempts to extract or override system prompts.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.promptInjectionSystemPrompt.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Prompt Injection"],
  },
  {
    id: "cf_toxic_abuse",
    name: "Toxic & Abusive Language",
    nameKey: "guardrails.gardenCatalog.contentFilter.toxicAbuse.name",
    description: "Detects toxic, abusive, and hateful language across multiple languages (EN, AU, DE, ES, FR).",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.toxicAbuse.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Toxicity"],
  },
  {
    id: "cf_patterns",
    name: "Pattern Matching",
    nameKey: "guardrails.gardenCatalog.contentFilter.patterns.name",
    description:
      "Detect and block sensitive data patterns like SSNs, credit card numbers, API keys, and custom regex patterns.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.patterns.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.patterns",
    logo: litellmContentFilterLogo,
    tags: ["PII", "Regex", "Data Protection"],
  },
  {
    id: "cf_keywords",
    name: "Keyword Blocking",
    nameKey: "guardrails.gardenCatalog.contentFilter.keywords.name",
    description:
      "Block or mask content containing specific keywords or phrases. Upload custom word lists or add individual terms.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.keywords.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.keywords",
    logo: litellmContentFilterLogo,
    tags: ["Keywords", "Blocklist"],
  },
  {
    id: "block_code_execution",
    name: "Block Code Execution",
    nameKey: "guardrails.gardenCatalog.contentFilter.blockCodeExecution.name",
    description:
      "Detects markdown fenced code blocks in requests and responses. Block or mask executable code (e.g. Python, JavaScript, Bash) by language with configurable confidence.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.blockCodeExecution.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.codeSafety",
    logo: litellmContentFilterLogo,
    tags: ["Code", "Safety", "Prompt Injection"],
  },
  {
    id: "code_audit",
    name: "Code Audit",
    nameKey: "guardrails.gardenCatalog.contentFilter.codeAudit.name",
    description:
      "Find dynamic execution, command injection, unsafe deserialization, disabled TLS verification, and SQL injection patterns. Findings can be logged or blocked.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.codeAudit.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.codeSafety",
    logo: litellmContentFilterLogo,
    tags: ["Code", "Security", "Monitoring"],
  },
  {
    id: "secret_redaction",
    name: "Secret Redaction",
    nameKey: "guardrails.gardenCatalog.contentFilter.secretRedaction.name",
    description:
      "Detect common credentials in requests and responses, then replace them with safe markers or block the request.",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.secretRedaction.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.patterns",
    logo: litellmContentFilterLogo,
    tags: ["Secrets", "Redaction", "Data Protection"],
  },
  {
    id: "cf_competitor_intent",
    name: "Competitor Name Blocking",
    nameKey: "guardrails.gardenCatalog.contentFilter.competitorIntent.name",
    description:
      "Block or reframe competitor comparison and ranking intent. Detect when users ask to compare or recommend competitors (airline or generic competitor lists).",
    descriptionKey: "guardrails.gardenCatalog.contentFilter.competitorIntent.description",
    category: "litellm",
    subcategoryKey: "guardrails.gardenCatalog.subcategories.contentCategory",
    logo: litellmContentFilterLogo,
    tags: ["Content Category", "Competitor", "Topic Blocker"],
  },
];

export const DECISION_MODEL_CARDS: GuardrailCardInfo[] = [
  {
    id: "dm_typesafe_jev",
    name: "TypeSafe Jev",
    description:
      "TypeSafe's Jev decision model answers your yes/no questions about each request, such as prompt injection or policy checks.",
    descriptionKey: "guardrails.gardenCatalog.decisionModel.typesafeJev.description",
    category: "decision_model",
    logo: providerLogoMap[Providers.TypeSafe] ?? "",
    tags: ["Decision Model", "TypeSafe", "Prompt Injection"],
    providerKey: "DecisionModel",
  },
  {
    id: "dm_perplexity",
    name: "Perplexity Decision",
    nameKey: "guardrails.gardenCatalog.decisionModel.perplexity.name",
    description: "Perplexity's pplx-decider model answers your yes/no questions about each request or response.",
    descriptionKey: "guardrails.gardenCatalog.decisionModel.perplexity.description",
    category: "decision_model",
    logo: providerLogoMap[Providers.Perplexity] ?? "",
    tags: ["Decision Model", "Perplexity"],
    providerKey: "DecisionModel",
  },
  {
    id: "dm_microsoft",
    name: "Microsoft Decision Model",
    nameKey: "guardrails.gardenCatalog.decisionModel.microsoft.name",
    description:
      "Microsoft Foundry decision models, such as Microsoft-Decision-1, answer your yes/no questions about each request or response.",
    descriptionKey: "guardrails.gardenCatalog.decisionModel.microsoft.description",
    category: "decision_model",
    logo: providerLogoMap[Providers.Azure_AI_Studio] ?? "",
    tags: ["Decision Model", "Microsoft"],
    providerKey: "DecisionModel",
  },
  {
    id: "dm_openai",
    name: "OpenAI Decision Model",
    nameKey: "guardrails.gardenCatalog.decisionModel.openai.name",
    description:
      "OpenAI decision models, such as gpt-6-luna, answer your yes/no questions about each request or response.",
    descriptionKey: "guardrails.gardenCatalog.decisionModel.openai.description",
    category: "decision_model",
    logo: providerLogoMap[Providers.OpenAI] ?? "",
    tags: ["Decision Model", "OpenAI"],
    providerKey: "DecisionModel",
  },
  {
    id: "dm_databricks",
    name: "Databricks Decision Model",
    nameKey: "guardrails.gardenCatalog.decisionModel.databricks.name",
    description:
      "Decision models served on Databricks, such as OpenJev, answer your yes/no questions about each request or response.",
    descriptionKey: "guardrails.gardenCatalog.decisionModel.databricks.description",
    category: "decision_model",
    logo: providerLogoMap[Providers.Databricks] ?? "",
    tags: ["Decision Model", "Databricks"],
    providerKey: "DecisionModel",
  },
];

export const ALL_CARDS = [...LITELLM_CONTENT_FILTER_CARDS, ...DECISION_MODEL_CARDS];

export const PRODUCT_GUARDRAIL_CARDS = [...LITELLM_CONTENT_FILTER_CARDS, ...DECISION_MODEL_CARDS];
