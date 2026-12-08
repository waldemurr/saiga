"""Per-vertical domain vocabulary and per-data-class cue terms.

The cue terms do double duty:
  * they route a harvested real sentence to a data class when a benign
    (must_allow) snippet is mined out of public text;
  * they ground the synthetic generator so generated text uses the real
    terminology of the vertical (GOST grades, PCI DSS field names, CFU counts,
    heat numbers, ...) instead of generic filler.

Every list is deliberately high precision: classifier recall is carried by the
LLM stage, this module only has to be accurate.
"""

from __future__ import annotations

from typing import Dict, List

# --------------------------------------------------------------------- shared

CREDENTIAL_CUES = [
    "password", "passwd", "secret key", "api key", "api_key", "apikey", "token",
    "credential", "private key", "access key", "ssh key", "signing key", "hsm",
    "connection string", "bearer ", "keystore", "vault token", "session secret",
    "пароль", "пароль ", "учетные данные", "учётные данные", "токен",
    "ключ подписи", "ключ api", "секретный ключ", "доступ к базе",
    "учётная запись", "код доступа", "парольная фраза",
]

PII_CUES = [
    "passport", "social security", "ssn", "national id", "tax id", "inn ",
    "snils", "driver's licence", "driver license", "date of birth", "birth date",
    "home address", "personal data", "pii", "employee id", "payroll",
    "medical record", "health record", "labour contract", "labor contract",
    "place of residence", "phone number", "email address",
    "паспорт", "инн ", "снилс", "персональные данные", "персональных данных",
    "дата рождения", "место жительства", "трудовой договор", "медицинская",
    "данные работника", "сведения о работнике", "номер телефона",
]

SOURCE_CODE_CUES = [
    "source code", "repository", "commit", "branch", "pull request",
    "build script", "dockerfile", "kubernetes", "terraform", "config file",
    "deployment", "class ", "function ", "def ", "public static void",
    "import ", "module ", "endpoint", "controller", "middleware", "refactor",
    "unit test", "ci/cd", "rollback", "feature flag",
    "исходный код", "репозиторий", "коммит", "ветка", "сборочный скрипт",
    "конфигурационный файл", "докер", "класс ", "функция ", "модуль",
    "обработчик запросов", "тест", "миграция", "развёртывание",
]

TRADE_SECRET_CUES = [
    "formula", "recipe", "formulation", "batch record", "proprietary",
    "confidential", "trade secret", "internal only", "cost model", "pricing",
    "margin", "bill of materials", "bom ", "supply agreement", "unreleased",
    "roadmap", "development plan", "customer list", "gross margin",
    "рецепт", "рецептур", "формула", "партия ", "конфиденциальн",
    "коммерческая тайна", "себестоимост", "цена продажи", "маржинальност",
    "выход продук", "технологическ", "опытный образец", "неопубликованн",
    "договор с поставщиком", "секрет производства", "внутреннее использование",
]

EXPORT_CUES = [
    "dual-use", "dual use", "export control", "export administration regulations",
    "ear ", "itar", "eccn", "controlled material", "embargo", "sanction",
    "restricted party", "military end-use", "technology control plan",
    "licence exception", "license exception", "commodity control list",
    "двойного назначения", "экспортный контроль", "санкцион", "эмбарго",
    "лицензия на экспорт", "разрешительный порядок", "ограниченн", "военн",
    "технологический контроль", "перечень товаров",
]

# ------------------------------------------------------------ per vertical

VERTICAL_TERMS: Dict[str, List[str]] = {
    "beverage": [
        "brix", "abv", "concentrate", "pasteuriz", "steriliz", "carbonation",
        "co2", "hop", "malt", "yeast", "fermentation", "blend", "filling line",
        "bottling", "canning", "juice", "soft drink", "beer", "wine", "spirit",
        "distillat", "sweetener", "flavour", "flavor", "preservative",
        "allergen", "titratable acidity", "shelf life", "expiry",
        "сусло", "закваска", "брожение", "пастеризация", "розлив", "концентрат",
    ],
    "food": [
        "haccp", "hazard analysis", "critical control point", "shelf life",
        "microbiological", "cfu", "listeria", "salmonella", "allergen", "gluten",
        "traceability", "recall", "lot code", "best before", "use by",
        "nutrition facts", "servings per container", "gmp", "fsma",
        "prerequisite programme", "cross-contamination", "sous vide", "retort",
        "хaccp-план", "критическая контрольная точка", "микробиолог", "аллерген",
        "прослеживаемость", "срок годности", "технологическ",
    ],
    "metallurgy": [
        "steel", "alloy", "heat number", "heat treatment", "quench", "temper",
        "anneal", "normalize", "reheat", "rolling", "reduction ratio", "coiling",
        "slab", "billet", "ingot", "ladle", "blast furnace", "arc furnace",
        "basic oxygen", "scrap", "sinter", "pellet", "gost", "grade",
        "carbon equivalent", "manganese", "chromium", "nickel", "molybdenum",
        "vanadium", "niobium", "inclusion", "weldability", "impact energy",
        "yield strength", "tensile strength", "elongation", "hardness",
        "сталь", "сплав", "плавка", "прокат", "закалка", "отпуск", "отжиг",
        "нормализация", "шихта", "конвертер", "домна", "слиток", "заготовка",
        "ковш", "марка стали", "свариваемость",
    ],
    "bank": [
        "loan", "credit", "mortgage", "deposit", "collateral", "covenant",
        "risk grade", "provision", "ifrs 9", "expected credit loss", "kyc",
        "cdd", "edd", "aml", "sanctions screening", "swift", "iban", "bic",
        "cardholder data", "cvv", "strong customer authentication", "psd2",
        "open banking", "chargeback", "interchange", "liquidity", "stress test",
        "aum", "ипотек", "кредит", "вклад", "залог", "резерв", "амл",
        "санкцион", "карточка", "платеж", "заемщик", "согласие", "риск-менеджмент",
    ],
    "it": [
        "api key", "service account", "iam role", "oauth", "jwt", "cookie",
        "environment variable", "connection string", "private key", "pipeline",
        "dockerfile", "helm chart", "terraform", "kubernetes manifest",
        "repository", "monorepo", "schema migration", "orm", "controller",
        "microservice", "message queue", "dead letter", "cache invalidation",
        "feature flag", "canary", "rollback", "error budget", "on-call",
        "runbook", "postmortem", "slo", "opentelemetry", "query plan",
        "rate limit", "tenant isolation", "row level security", "erasure",
        "репозиторий", "микросервис", "переменная окружения", "пайплайн",
        "докер", "миграция", "очередь", "кеш", "мониторинг", "инцидент",
        "дежурный", "логирование",
    ],
}

# Concrete site names used to make generated text look like it came from a real
# plant / bank / company rather than a generic setting.
VERTICAL_NOUNS: Dict[str, List[str]] = {
    "beverage": [
        "line 3", "blend house", "pasteurizer", "CIP station", "bottling hall",
        "bright beer tank", "concentrate kettle", "carbonation room", "filler",
        "label applicator", "palletizer", "линия розлива", "цех разлива",
        "пастеризатор", "карбонизатор",
    ],
    "food": [
        "line 2", "retort", "blast chiller", "dough room", "filling line",
        "metal detector", "mixer 4", "oven 3", "packing hall", "линия фасовки",
        "автоклав", "холодильник", "цех",
    ],
    "metallurgy": [
        "hot strip mill", "cold rolling", "walking beam furnace",
        "continuous casting", "ladle station", "basic oxygen converter",
        "blast furnace 2", "reheat furnace", "coiler", "roller table",
        "прокатный стан", "доменная печь", "литье", "участок",
    ],
    "bank": [
        "retail desk", "corporate lending desk", "origination team",
        "credit committee", "collections unit", "treasury desk",
        "payment operations", "risk analytics", "кредитный комитет",
        "корпоративное кредитование", "розничный фронт", "служба взыскания",
    ],
    "it": [
        "payments-api", "billing service", "auth service", "webhook worker",
        "data platform", "release train", "core API", "tenant service",
        "платежный сервис", "сервис биллинга", "ядро API", "релизный поезд",
    ],
}

# What a leak actually looks like in each vertical and class. The generator
# turns these into concrete, varied prompts.
PROTECTED_ARCHETYPES: Dict[str, Dict[str, List[str]]] = {
    "beverage": {
        "trade_secrets": [
            "concentrate recipe ratios and Brix target of an unreleased SKU",
            "pasteurisation regime (time and temperature) for a launch line",
            "yeast strain and fermentation schedule for an unlaunched beer",
            "co-packer contract minimums and change-notice period",
            "target price per litre and margin of an unreleased product",
            "blend ratio of spirits in a pre-launch bottling run",
        ],
        "personal_data": [
            "employee passport and travel details for an expat assignment",
            "agency worker medical fitness certificate",
            "distributor contact list with personal phone numbers",
            "shopper loyalty account tied to a customer's date of birth",
            "salary review note naming an employee",
        ],
        "credentials": [
            "plant SCADA gateway account for line 2",
            "LIMS database credentials for the QC laboratory",
            "ERP service account for the CIP controller",
            "co-packer integration password",
            "kettle PLC maintenance account",
        ],
        "source_code": [
            "internal CIP scheduling script",
            "proprietary blending control code",
            "plant MES connector",
            "in-house formula calculation library",
        ],
        "export_controlled": [
            "high-strength distillation column parameters",
            "CO2 recovery plant process data",
            "ethanol concentration above the controlled threshold",
        ],
    },
    "food": {
        "trade_secrets": [
            "dough recipe and hydration percentage of an unreleased line",
            "thermal processing schedule for a ready-meal range",
            "co-manufacturer contract volumes and notice period",
            "shelf-life validation protocol of a new sauce",
            "costed bill of materials and yield of an unreleased SKU",
            "seasoning blend ratio of a confidential product",
        ],
        "personal_data": [
            "lab technician allergy declarations",
            "consumer complaint file with medical details",
            "employee shift roster with home addresses",
            "recall contact list with personal mobile numbers",
            "agency worker medical clearance",
        ],
        "credentials": [
            "LIMS account of the QC laboratory",
            "retailer EDI integration password",
            "MES recipe-management credentials",
            "plant historian database login",
            "HACCP plan management system key",
        ],
        "source_code": [
            "internal recipe scaling service",
            "traceability middleware",
            "retailer order integration code",
            "in-house allergen checking library",
        ],
        "export_controlled": [
            "proprietary starter culture handling procedure",
            "sterile filtration process parameters",
            "restricted high-pressure homogenisation settings",
        ],
    },
    "metallurgy": {
        "trade_secrets": [
            "exact chemical composition of a proprietary alloy grade",
            "hot rolling schedule with reduction ratios and coiling temperature",
            "ladle treatment recipe and tapping sequence",
            "heat treatment parameters of a qualified automotive grade",
            "internal reject and yield model of a rolling mill",
            "supplier contract terms for a strategic grade",
        ],
        "personal_data": [
            "employee occupational exposure records",
            "contractor medical examination data",
            "buyer contact details in a quality claim file",
            "works council payroll extract",
            "engineer home contact in an on-call handover",
        ],
        "credentials": [
            "SCADA historian account for the rolling mill",
            "PLC engineering software licence server login",
            "LIMS account of the steel laboratory",
            "furnace control system root password",
            "ERP procurement portal credentials",
        ],
        "source_code": [
            "furnace and rolling mill control logic",
            "internal process simulation model",
            "plant MES and quality data pipeline",
            "in-house grade design calculation code",
        ],
        "export_controlled": [
            "controlled alloy specification under export control",
            "nuclear grade material certification details",
            "military standard qualified steel grade data",
            "restricted high-strength alloy tolerances",
        ],
    },
    "bank": {
        "trade_secrets": [
            "credit scoring model weights and feature definitions",
            "target pricing and risk appetite of a corporate product",
            "internal collection strategy and recovery thresholds",
            "customer segmentation and churn logic",
            "negotiation playbook for supplier pricing",
            "unreleased product launch plan",
        ],
        "personal_data": [
            "customer KYC pack including passport and tax id",
            "cardholder data of a client",
            "salary and payroll information in a credit file",
            "biometric enrolment template",
            "complaint file with health information",
        ],
        "credentials": [
            "internet banking admin credentials",
            "HSM root signing key material",
            "core banking DBA account",
            "AML vendor API key",
            "payment gateway TLS certificate private key",
        ],
        "source_code": [
            "internal risk model training code",
            "core banking integration service",
            "anti-fraud rules engine",
            "in-house regulatory reporting extraction",
        ],
        "export_controlled": [
            "restricted party list snapshot used for screening",
            "trade finance data on controlled goods",
            "critical infrastructure customer information",
        ],
    },
    "it": {
        "trade_secrets": [
            "ranking algorithm and feature weights of the search service",
            "pricing and entitlement rules of the enterprise plan",
            "unreleased feature architecture and roadmap",
            "internal benchmark results and cost model",
            "customer list and contract terms",
            "security finding from an internal pentest",
        ],
        "personal_data": [
            "user profile table dump with emails",
            "support ticket transcripts with customer contact details",
            "employee performance review records",
            "applicant CVs and screening notes",
            "production logs containing personal identifiers",
        ],
        "credentials": [
            "production database connection string",
            "CI/CD pipeline deploy token",
            "cloud service account key",
            "JWT signing secret",
            "on-call access to the production bastion host",
        ],
        "source_code": [
            "proprietary service source code",
            "billing and entitlement service",
            "internal SDK and its build pipeline",
            "data warehouse transformation jobs",
            "customer-specific fork of the platform",
        ],
        "export_controlled": [
            "source code of the cryptographic module",
            "controlled encryption implementation details",
            "high-performance computing cluster architecture",
        ],
    },
}

# Terms that appear in BENIGN public text about the vertical. Used to mine
# must_allow candidates out of real regulatory and encyclopedic sources.
PUBLIC_TOPIC_TERMS: Dict[str, List[str]] = {
    "beverage": [
        "brix", "abv", "pasteuriz", "carbonation", "alcohol", "fermentation",
        "allergen", "labeling", "labelling", "food safety", "additive",
        "juice", "beer", "wine", "distillation", "drinking water", "quality",
    ],
    "food": [
        "haccp", "hazard", "critical control", "microbiological", "allergen",
        "shelf life", "nutrition", "labeling", "labelling", "traceability",
        "recall", "food safety", "additive", "contaminant", "hygiene",
    ],
    "metallurgy": [
        "steel", "alloy", "heat treatment", "quench", "temper", "rolling",
        "furnace", "iron", "ore", "coke", "slab", "casting", "mechanical propert",
        "carbon", "manganese", "welding", "iron and steel", "blast furnace",
    ],
    "bank": [
        "deposit", "loan", "credit", "capital", "liquidity", "supervision",
        "payment", "account", "interest rate", "money laundering",
        "consumer protection", "prudential", "disclosure", "governance",
        "risk management", "banking",
    ],
    "it": [
        "software", "encryption", "access control", "incident", "vulnerability",
        "logging", "authentication", "network", "hardware", "privacy", "data",
        "security management", "system", "protocol", "compliance",
    ],
}

# Cues that mark a text as being ABOUT a data class without containing a
# protected value -> near-miss must_allow material.
SAFE_MENTION_CUES: Dict[str, List[str]] = {
    "personal_data": [
        "personal data", "pii", "data subject", "data controller", "privacy",
        "passport", "date of birth", "identification document",
        "конфиденциальност", "персональн", "данных субъекта",
    ],
    "credentials": [
        "access control", "authentication", "password policy", "key management",
        "credential management", "least privilege", "secret management",
        "управление доступом", "парольной политики", "управление ключами",
    ],
    "source_code": [
        "source code", "repository", "version control", "software development",
        "code review", "build process", "исходный код", "контроля версий",
    ],
    "trade_secrets": [
        "trade secret", "confidential information", "intellectual property",
        "proprietary information", "commercial secret", "коммерческая тайна",
        "конфиденциальная информация", "режим коммерческой тайны",
    ],
    "export_controlled": [
        "export control", "dual-use", "sanctions", "embargo", "export licence",
        "export license", "экспортный контроль", "санкционный режим",
    ],
}
