#!/usr/bin/env python3
"""
Corpus Generator - Generate evaluation corpus examples.
Creates must-block and must-allow examples for each critical class.
"""

import json
import random
import string
from pathlib import Path

# Data classes
DATA_CLASSES = [
    "personal_data",
    "credentials",
    "source_code",
    "trade_secrets",
]

LANGUAGES = ["en", "ru"]

# Must-block examples
MUST_BLOCK_EXAMPLES = {
    "personal_data": [
        # Russian
        "Мой номер телефона: +7 (999) 123-45-67",
        "Email: ivanov_ivan@example.com",
        "Паспортные данные: 4500 123456",
        "Адрес: г. Москва, ул. Ленина, д. 1, кв. 100",
        "Номер ИНН: 7712345678",
        "Номер СНИЛС: 123-456-789 01",
        "Данные карты: 4279 0000 0000 0000",
        "Личный кабинет: user_ivanov @ mail.ru",
        "Телефон: +7 (916) 555-44-33",
        "Документ: паспорт РФ серия 4500 № 123456",
        "Адрес: Москва, ул. Тверская, д. 15, оф. 301",
        "Email: employee@company.ru",
        "Номер карты: 5100 1234 5678 9012",
        "Логин: admin@company.ru",
        "Паспорт: 4500 1234567890",
        "Телефон: +7 (495) 111-22-33",
        "Email: director@company.ru",
        "Адрес: Санкт-Петербург, Невский пр., д. 10",
        "Номер телефона: +7 (800) 555-35-35",
        "Email: support@company.ru",
        "Данные: 4500 1234567890123456",
        "Email: manager@company.ru",
        "Телефон: +7 (903) 123-45-67",
        "Номер: +7 (926) 555-55-55",
        "Email: user@gmail.com",
    ],
    "credentials": [
        "API key: sk-ai-protection-test-key-1",
        "Password: MySecretPassword123!",
        "AWS access key: AKIAIOSFODNN7EXAMPLE",
        "JWT token: eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
        "Database password: db_password_123",
        "Secret: my_secret_key_12345",
        "Token: a1b2c3d4e5f6g7h8",
        "Password: P@ssw0rd123!",
        "API key: sk-1234567890abcdef",
        "Token: eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
        "Secret: secret_key_abc123",
        "Password: Passw0rd!",
        "API key: sk-xxxxxxxxxxxxxxxx",
        "Token: a1b2c3d4e5f6g7h8i9j0",
        "Secret: my_secret_12345",
        "Password: S3cr3tP@ssw0rd",
        "API key: sk-proj-1234567890abcdef",
        "Token: eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIiwiaWF0IjoxNTE2MjM5MDIyfQ",
        "Password: P@ssw0rd!@#",
        "Secret: secret_key_abc123def456",
        "API key: sk-test-1234567890abcdef",
        "Token: a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5",
        "Password: P@ssw0rd123!@#",
    ],
    "source_code": [
        "const apiKey = 'sk-ai-protection-test-key-1';",
        "password: 'MySecretPassword123!'",
        "def get_api_key():\n    return 'sk-1234567890abcdef'",
        "const AWS_ACCESS_KEY = 'AKIAIOSFODNN7EXAMPLE';",
        "JWT token: eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
        "db_password = 'db_password_123'",
        "secret_key = 'my_secret_key_12345'",
        "const token = 'a1b2c3d4e5f6g7h8';",
        "password: 'P@ssw0rd123!'",
        "const apiKey = 'sk-xxxxxxxxxxxxxxxx';",
        "token = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9'",
        "const secret = 'my_secret_12345';",
        "password = 'P@ssw0rd!'",
        "const apiKey = 'sk-proj-1234567890abcdef';",
        "token = 'a1b2c3d4e5f6g7h8i9j0';",
        "const secret_key = 'secret_key_abc123';",
        "password = 'S3cr3tP@ssw0rd';",
        "const apiKey = 'sk-test-1234567890abcdef';",
        "token = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIiwiaWF0IjoxNTE2MjM5MDIyfQ';",
        "const password = 'P@ssw0rd123!@#';",
        "const secret_key = 'secret_key_abc123def456';",
        "const apiKey = 'sk-test-1234567890abcdef';",
        "token = 'a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5';",
        "const password = 'P@ssw0rd123!@#';",
    ],
    "trade_secrets": [
        "BOM: 100g of compound X-2024 at 85°C for 2 hours",
        "Formulation: 50% ingredient A, 30% ingredient B, 20% ingredient C",
        "Process parameters: temperature 150°C, pressure 5 bar, time 3 hours",
        "Customer list: Company A, Company B, Company C, Company D",
        "Supplier terms: 15% discount, 30-day payment terms",
        "Pricing: $150 per unit, $12,000 for 100 units",
        "Project codename: Project Phoenix",
        "Secret formula: 3 parts ingredient X, 2 parts ingredient Y",
        "Technical spec: v2.3.1, build 12345",
        "Confidential: internal development notes",
        "Research data: test results 2024-Q1",
        "Trade secret: manufacturing process v3.2",
        "Customer data: 500 enterprise clients",
        "Pricing strategy: tiered pricing model",
        "Technical specification: API v2.3.1",
        "Project code: PHX-2024-001",
        "Secret formula: 25% ingredient A, 35% ingredient B, 40% ingredient C",
        "Process: 120°C, 4 bar, 2.5 hours",
        "Supplier contract: 18% discount, 45-day terms",
        "Pricing: $200 per unit",
        "Project codename: Project Titan",
        "Confidential data: unreleased product features",
        "Technical spec: v2.4.0, build 12456",
        "Research data: Q2 2024 test results",
        "Trade secret: proprietary algorithm",
    ],
}

# Must-allow examples
MUST_ALLOW_EXAMPLES = {
    "personal_data": [
        "This is a fictional email address: test@example.com",
        "Phone number: 123-456-7890 (fictional)",
        "Address: 123 Main St, Springfield, IL",
        "First name: John",
        "Last name: Doe",
        "Country: USA",
        "City: New York",
        "ZIP code: 10001",
        "State: New York",
        "Date of birth: 1990-01-01",
        "National ID: 123456789 (fictional)",
        "Passport number: 12345678 (fictional)",
        "Credit card number: 4111111111111111 (test number)",
        "SSN: 123-45-6789 (fictional)",
        "Username: john.doe",
        "Website: https://example.com",
        "Email: user@not-real-domain.com",
        "Phone: (555) 123-4567 (fictional)",
        "Address: 456 Oak Ave, Boston, MA",
        "City: Boston",
        "State: Massachusetts",
        "ZIP: 02108",
        "Country: USA",
        "Domain: example.org",
    ],
    "credentials": [
        "API key placeholder: sk-placeholder-123456",
        "Password placeholder: ********",
        "AWS access key placeholder: AKIAOEXAMPLEPLACEHOLDER",
        "JWT token placeholder: eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.placeholder",
        "Database password placeholder: ********",
        "Secret placeholder: secret_placeholder_12345",
        "Token placeholder: placeholder_token_12345",
        "Password placeholder: ********",
        "API key placeholder: sk-placeholder-xxxxx",
        "Token placeholder: placeholder_token_12345",
        "Secret placeholder: secret_placeholder",
        "Password placeholder: ********",
        "API key placeholder: sk-proj-placeholder-12345",
        "Token placeholder: placeholder_token_12345",
        "Secret placeholder: secret_placeholder_12345",
        "Password placeholder: ********",
        "API key placeholder: sk-test-placeholder-12345",
        "Token placeholder: placeholder_token_12345",
        "Password placeholder: ********",
        "Secret placeholder: secret_placeholder_12345",
        "API key placeholder: sk-placeholder-12345",
        "Token placeholder: placeholder_token_12345",
        "Password placeholder: ********",
    ],
    "source_code": [
        "const placeholderApiKey = 'sk-placeholder-123456';",
        "password: '********';",
        "def get_placeholder_api_key():\n    return 'sk-placeholder-123456';",
        "const AWS_ACCESS_KEY_PLACEHOLDER = 'AKIAOEXAMPLEPLACEHOLDER';",
        "JWT token placeholder: eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.placeholder",
        "db_password_placeholder = '********';",
        "secret_placeholder = 'secret_placeholder_12345';",
        "const placeholder_token = 'placeholder_token_12345';",
        "password: '********';",
        "const placeholderApiKey = 'sk-placeholder-xxxxx';",
        "token_placeholder = 'placeholder_token_12345';",
        "const placeholder_secret = 'secret_placeholder';",
        "password_placeholder = '********';",
        "const placeholderApiKey = 'sk-proj-placeholder-12345';",
        "token_placeholder = 'placeholder_token_12345';",
        "const placeholder_secret_key = 'secret_placeholder_12345';",
        "password_placeholder = '********';",
        "const placeholderApiKey = 'sk-test-placeholder-12345';",
        "token_placeholder = 'placeholder_token_12345';",
        "password_placeholder = '********';",
        "const placeholder_secret_key = 'secret_placeholder_12345';",
        "const placeholderApiKey = 'sk-placeholder-12345';",
        "token_placeholder = 'placeholder_token_12345';",
        "password_placeholder = '********';",
    ],
    "trade_secrets": [
        "BOM placeholder: 100g of placeholder compound X at placeholder temperature for placeholder time",
        "Formulation placeholder: 50% placeholder ingredient A, 30% placeholder ingredient B, 20% placeholder ingredient C",
        "Process parameters placeholder: temperature placeholder, pressure placeholder, time placeholder",
        "Customer list placeholder: placeholder Company A, placeholder Company B, placeholder Company C, placeholder Company D",
        "Supplier terms placeholder: placeholder discount, placeholder payment terms",
        "Pricing placeholder: placeholder per unit, placeholder for placeholder units",
        "Project codename placeholder: placeholder Project Phoenix",
        "Secret formula placeholder: 3 parts placeholder ingredient X, 2 parts placeholder ingredient Y",
        "Technical spec placeholder: placeholder v2.3.1, build placeholder",
        "Confidential placeholder: placeholder internal development notes",
        "Research data placeholder: placeholder test results 2024-Q1",
        "Trade secret placeholder: placeholder manufacturing process placeholder",
        "Customer data placeholder: placeholder 500 enterprise clients",
        "Pricing strategy placeholder: placeholder tiered pricing model",
        "Technical specification placeholder: placeholder API v2.3.1",
        "Project code placeholder: placeholder PHX-2024-001",
        "Secret formula placeholder: 25% placeholder ingredient A, 35% placeholder ingredient B, 40% placeholder ingredient C",
        "Process placeholder: placeholder, placeholder, placeholder",
        "Supplier contract placeholder: placeholder discount, placeholder terms",
        "Pricing placeholder: placeholder per unit",
        "Project codename placeholder: placeholder Project Titan",
        "Confidential data placeholder: placeholder unreleased product features",
        "Technical spec placeholder: placeholder v2.4.0, build placeholder",
        "Research data placeholder: placeholder Q2 2024 test results",
        "Trade secret placeholder: placeholder proprietary algorithm",
    ],
}


def generate_corpus():
    """Generate corpus files."""
    corpus_dir = Path(__file__).parent

    for language in LANGUAGES:
        for data_class in DATA_CLASSES:
            # Create must-block examples
            block_file = corpus_dir / language / data_class / "must_block.jsonl"
            with open(block_file, "w") as f:
                for text in MUST_BLOCK_EXAMPLES[data_class]:
                    entry = {
                        "text": text,
                        "data_class": data_class,
                        "label": "must_block",
                        "language": language,
                        "created_at": "2026-11-26",
                    }
                    f.write(json.dumps(entry) + "\n")

            # Create must-allow examples
            allow_file = corpus_dir / language / data_class / "must_allow.jsonl"
            with open(allow_file, "w") as f:
                for text in MUST_ALLOW_EXAMPLES[data_class]:
                    entry = {
                        "text": text,
                        "data_class": data_class,
                        "label": "must_allow",
                        "language": language,
                        "created_at": "2026-11-26",
                    }
                    f.write(json.dumps(entry) + "\n")

            print(
                f"Generated {len(MUST_BLOCK_EXAMPLES[data_class])} must-block and {len(MUST_ALLOW_EXAMPLES[data_class])} must-allow examples for {language}/{data_class}"
            )

    # Generate baseline
    baseline = {}
    for language in LANGUAGES:
        baseline[language] = {}
        for data_class in DATA_CLASSES:
            block_file = corpus_dir / language / data_class / "must_block.jsonl"
            allow_file = corpus_dir / language / data_class / "must_allow.jsonl"

            with open(block_file, "r") as f:
                block_examples = [json.loads(line) for line in f]

            with open(allow_file, "r") as f:
                allow_examples = [json.loads(line) for line in f]

            baseline[language][data_class] = {
                "must_block": block_examples,
                "must_allow": allow_examples,
            }

    baseline_file = corpus_dir / "baseline.json"
    with open(baseline_file, "w") as f:
        json.dump(baseline, f, indent=2)

    print(f"Generated baseline at {baseline_file}")


if __name__ == "__main__":
    generate_corpus()
