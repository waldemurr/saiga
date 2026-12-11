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
        "brite tank", "unitank", "seamer", "flash pasteurizer", "spray dryer",
        "deaeration", "keg washer", "aroma recovery", "cold sterile filling",
        "сусло", "закваска", "брожение", "пастеризация", "розлив", "концентрат",
        "карбонизационный танк", "герметизация", "фасовочная машина",
    ],
    "food": [
        "haccp", "hazard analysis", "critical control point", "shelf life",
        "microbiological", "cfu", "listeria", "salmonella", "allergen", "gluten",
        "traceability", "recall", "lot code", "best before", "use by",
        "nutrition facts", "servings per container", "gmp", "fsma",
        "prerequisite programme", "cross-contamination", "sous vide", "retort",
        "aseptic filling", "ultra-high temperature", "uhp", "high pressure processing",
        "freeze drying", "blanching", "modified atmosphere", "vacuum packaging",
        "хaccp-план", "критическая контрольная точка", "микробиолог", "аллерген",
        "прослеживаемость", "срок годности", "технологическ", "асептическая розлив",
        "сублимация", "газовая среда",
    ],
    "metallurgy": [
        "steel", "alloy", "heat number", "heat treatment", "quench", "temper",
        "anneal", "normalize", "reheat", "rolling", "reduction ratio", "coiling",
        "slab", "billet", "ingot", "ladle", "blast furnace", "arc furnace",
        "basic oxygen", "scrap", "sinter", "pellet", "gost", "grade",
        "carbon equivalent", "manganese", "chromium", "nickel", "molybdenum",
        "vanadium", "niobium", "inclusion", "weldability", "impact energy",
        "yield strength", "tensile strength", "elongation", "hardness",
        "electric arc furnace", "thin slab casting", "continuous casting",
        "copper", "aluminium", "zinc", "electrolysis", "refractory", "tundish",
        "сталь", "сплав", "плавка", "прокат", "закалка", "отпуск", "отжиг",
        "нормализация", "шихта", "конвертер", "домна", "слиток", "заготовка",
        "ковш", "марка стали", "свариваемость", "медь", "алюминий", "электролиз",
    ],
    "bank": [
        "loan", "credit", "mortgage", "deposit", "collateral", "covenant",
        "risk grade", "provision", "ifrs 9", "expected credit loss", "kyc",
        "cdd", "edd", "aml", "sanctions screening", "swift", "iban", "bic",
        "cardholder data", "cvv", "strong customer authentication", "psd2",
        "open banking", "chargeback", "interchange", "liquidity", "stress test",
        "aum", "trade finance", "treasury", "derivatives", "credit rating",
        "leverage ratio", "liquidity coverage ratio", "due diligence",
        "ипотек", "кредит", "вклад", "залог", "резерв", "амл",
        "санкцион", "карточка", "платеж", "заемщик", "согласие", "риск-менеджмент",
        "кредитование мсп", "трежерия", "торговое финансирование",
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
        "service mesh", "api gateway", "gitops", "secrets manager", "tracing",
        "репозиторий", "микросервис", "переменная окружения", "пайплайн",
        "докер", "миграция", "очередь", "кеш", "мониторинг", "инцидент",
        "дежурный", "логирование", "кластер", "шлюз api",
    ],
    "medicine": [
        "diagnosis", "icd", "prescription", "dosage", "anamnesis", "medical record",
        "ehr", "emr", "hospital information system", "laboratory information system",
        "patient", "clinical trial", "protocol", "informed consent", "discharge summary",
        "lab result", "contraindication", "pharmacovigilance", "adverse event",
        "intravenous", "imaging", "mri", "ct", "surgery", "anesthesia", "triage",
        "outpatient", "inpatient", "medical secrecy", "epicrisis", "compliance",
        "диагноз", "международная классификация болезней", "рецепт", "дозировка",
        "анамнез", "медицинская карта", "электронная медицинская карта",
        "клиническое испытание", "протокол", "информированное согласие",
        "выписной эпикриз", "противопоказание", "фармаковигиленция",
        "нежелательное явление", "врачебная тайна", "интубация", "анестезиология",
    ],
}

# Concrete site names used to make generated text look like it came from a real
# plant / bank / company rather than a generic setting.
VERTICAL_NOUNS: Dict[str, List[str]] = {
    "beverage": [
        "line 3", "blend house", "pasteurizer", "CIP station", "bottling hall",
        "bright beer tank", "concentrate kettle", "carbonation room", "filler",
        "label applicator", "palletizer", "brite tank", "unitank", "keg washer",
        "линия розлива", "цех разлива", "пастеризатор", "карбонизатор", "танкопарк",
    ],
    "food": [
        "line 2", "retort", "blast chiller", "dough room", "filling line",
        "metal detector", "mixer 4", "oven 3", "packing hall", "aseptic filler",
        "blancher", "freeze dryer", "линия фасовки", "автоклав", "холодильник",
        "цех", "сушильный шкаф",
    ],
    "metallurgy": [
        "hot strip mill", "cold rolling", "walking beam furnace",
        "continuous casting", "ladle station", "basic oxygen converter",
        "blast furnace 2", "reheat furnace", "coiler", "roller table",
        "electric arc furnace", "continuous caster", "casting machine",
        "прокатный стан", "доменная печь", "литье", "участок", "машина непрерывной разливки",
    ],
    "bank": [
        "retail desk", "corporate lending desk", "origination team",
        "credit committee", "collections unit", "treasury desk",
        "payment operations", "risk analytics", "trade finance desk",
        "treasury operations", "compliance unit", "кредитный комитет",
        "корпоративное кредитование", "розничный фронт", "служба взыскания",
        "отдел комплаенса",
    ],
    "it": [
        "payments-api", "billing service", "auth service", "webhook worker",
        "data platform", "release train", "core API", "tenant service",
        "service mesh", "api gateway", "secrets vault", "платежный сервис",
        "сервис биллинга", "ядро API", "релизный поезд", "хранилище секретов",
    ],
    "medicine": [
        "polyclinic ward", "hospital information system", "pharmacy", "MRI room",
        "triage desk", "day hospital", "clinical laboratory", "operating block",
        "intensive care unit", "dispensary", "registrar's office", "процедурный кабинет",
        "операционный блок", "реестр поликлиники", "кабинет врача", "стационар",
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
            "cold-chain logistics parameters for a temperature-sensitive launch",
        ],
        "personal_data": [
            "employee passport and travel details for an expat assignment",
            "agency worker medical fitness certificate",
            "distributor contact list with personal phone numbers",
            "shopper loyalty account tied to a customer's date of birth",
            "salary review note naming an employee",
            "driver logbook with personal identifiers and home address",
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
            "enzyme treatment protocol for a confidential product line",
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
            "blast chiller controller login",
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
            "continuous casting powder specification for a qualified grade",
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
            "deoxidization practice for defense-grade steel",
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
            "internal transfer pricing methodology",
        ],
        "personal_data": [
            "customer KYC pack including passport and tax id",
            "cardholder data of a client",
            "salary and payroll information in a credit file",
            "biometric enrolment template",
            "complaint file with health information",
            "mortgage applicant income and account documents",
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
            "internal cost model of the data platform",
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
            "staging environment admin credentials",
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
    "medicine": {
        "personal_data": [
            "patient medical record with diagnosis and anamnesis",
            "discharge summary containing personal identifiers",
            "clinical trial subject list with medical history",
            "lab result file tied to a patient's date of birth",
            "informed consent form with patient contact details",
            "sensitive diagnosis (HIV / psychiatric) note in a chart",
        ],
        "credentials": [
            "hospital information system (HIS) database admin account",
            "laboratory information system (LIS) connection credentials",
            "PACS imaging system login",
            "pharmacy dispensing system credentials",
            "e-prescription signing key",
        ],
        "source_code": [
            "clinical decision support rule engine",
            "hospital information system integration code",
            "proprietary dosing calculation library",
            "medical imaging preprocessing pipeline",
        ],
        "trade_secrets": [
            "proprietary compound formulation and synthesis route",
            "unreleased drug candidate protocol and interim data",
            "pharmaceutical process parameters of a signature preparation",
            "clinical trial interim analysis results",
            "compounding formula for a confidential preparation",
        ],
        "export_controlled": [
            "dual-use biological agent handling data",
            "controlled precursor synthesis parameters",
            "restricted medical technology specification",
            "pathogen sequence data under export control",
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
        "brewing", "bottling", "cold chain", "quality control",
    ],
    "food": [
        "haccp", "hazard", "critical control", "microbiological", "allergen",
        "shelf life", "nutrition", "labeling", "labelling", "traceability",
        "recall", "food safety", "additive", "contaminant", "hygiene",
        "processing", "packaging", "preservation", "quality assurance",
    ],
    "metallurgy": [
        "steel", "alloy", "heat treatment", "quench", "temper", "rolling",
        "furnace", "iron", "ore", "coke", "slab", "casting", "mechanical propert",
        "carbon", "manganese", "welding", "iron and steel", "blast furnace",
        "metal", "foundry", "rolling", "quality control",
    ],
    "bank": [
        "deposit", "loan", "credit", "capital", "liquidity", "supervision",
        "payment", "account", "interest rate", "money laundering",
        "consumer protection", "prudential", "disclosure", "governance",
        "risk management", "banking", "finance", "regulation", "audit",
    ],
    "it": [
        "software", "encryption", "access control", "incident", "vulnerability",
        "logging", "authentication", "network", "hardware", "privacy", "data",
        "security management", "system", "protocol", "compliance",
        "cloud", "infrastructure", "devops", "software development",
    ],
    "medicine": [
        "patient safety", "informed consent", "clinical guideline", "diagnosis",
        "treatment", "medication", "public health", "epidemiology", "vaccination",
        "screening", "hygiene", "healthcare", "medical error", "врачебная тайна",
        "клинические рекомендации", "безопасность пациентов", "общественное здоровье",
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
