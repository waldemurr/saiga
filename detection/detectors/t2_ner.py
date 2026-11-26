"""T2 detectors using Presidio and GLiNER for multilingual NER."""

import logging
import time
from typing import list, Optional

from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig

from contracts.v0.finding import Finding, Span

# Configure logging
logger = logging.getLogger(__name__)


class PresidioRecognizer(PatternRecognizer):
    """Custom Presidio recognizer for Russian/English identifiers."""

    PATTERNS = [
        Pattern(
            "passport",
            r'\b[0-9]{4}\s*[0-9]{6}\b',  # Format: XXXX XXXXXX (simplified)
            0.9,
        ),
        Pattern(
            "inn",
            r'\b[0-9]{10,12}\b',  # Russian INN (10-12 digits)
            0.9,
        ),
        Pattern(
            "email",
            r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b',
            0.85,
        ),
        Pattern(
            "phone",
            r'\b(\+?7|8)?[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}\b',
            0.8,
        ),
    ]

    CONTEXT = [
        "passport",
        "inn",
        "email",
        "phone",
        "document",
        "identification",
        "contact",
    ]

    def __init__(self):
        super().__init__(
            supported_entity="PERSON",
            patterns=self.PATTERNS,
            context=self.CONTEXT,
        )


class T2Detector:
    """T2 detector implementation using Presidio and GLiNER."""

    def __init__(
        self,
        language: str = "en",
        model_name: str = "xlm-roberta-large-finetuned-conll03-english",
        use_gliner: bool = True,
    ):
        """
        Initialize T2 detector.

        Args:
            language: Language to detect (en, ru)
            model_name: GLiNER model name
            use_gliner: Whether to use GLiNER for NER
        """
        self.language = language
        self.use_gliner = use_gliner

        # Initialize Presidio
        self.analyzer = AnalyzerEngine()
        self.analyzer.load_predefined_analyzers()

        # Add custom recognizers for Russian/English
        self.custom_recognizers = [
            PresidioRecognizer(),
        ]
        self.analyzer.add_recognizer(self.custom_recognizers[0])

        # Initialize anonymizer
        self.anonymizer = AnonymizerEngine()

        # GLiNER model (if enabled)
        self.gliner_model = None
        if use_gliner:
            try:
                from gliner import GLiNER
                self.gliner_model = GLiNER.from_pretrained("xlm-roberta-large")
                logger.info(f"T2 detector initialized with GLiNER model for {language}")
            except Exception as e:
                logger.warning(f"Failed to load GLiNER model: {e}. Using Presidio only.")
                self.use_gliner = False

    async def detect(
        self,
        text: str,
        detector_version: str,
        request_id: str,
    ) -> list[Finding]:
        """
        Run T2 detection on text.

        Args:
            text: Text to analyze
            detector_version: Detector version
            request_id: Request ID for logging

        Returns:
            List of findings
        """
        start_time = time.time()

        findings = []

        # Detect with Presidio
        presidio_findings = await self._detect_presidio(text)
        findings.extend(presidio_findings)

        # Detect with GLiNER (if enabled)
        if self.use_gliner:
            gliner_findings = await self._detect_gliner(text)
            findings.extend(gliner_findings)

        # Calculate latency
        latency_ms = (time.time() - start_time) * 1000

        # Create evidence reference (hash of text)
        import hashlib
        evidence_ref = hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]

        # Convert findings to Finding objects
        finding_objects = []
        for finding in findings:
            finding_objects.append(
                Finding(
                    id=f"find_{request_id[:20]}_{len(finding_objects)}",
                    data_class=finding['data_class'],
                    detector="t2",
                    detector_version=detector_version,
                    confidence=finding['confidence'],
                    spans=[Span(start=finding['start'], end=finding['end'])],
                    reason=finding['reason'],
                    evidence_ref=evidence_ref,
                )
            )

        logger.info(
            f"T2 detection complete: {len(finding_objects)} findings, "
            f"latency={latency_ms:.1f}ms, request={request_id}"
        )

        return finding_objects

    async def _detect_presidio(self, text: str) -> list[dict]:
        """Detect sensitive data using Presidio."""
        findings = []

        try:
            # Analyze text
            results = self.analyzer.analyze(
                text=text,
                language=self.language,
                entities=[
                    "PERSON",
                    "EMAIL_ADDRESS",
                    "PHONE_NUMBER",
                    "CREDIT_CARD",
                    "IP_ADDRESS",
                    "US_PASSPORT",
                    "RUSSIAN_INN",
                ],
                score_threshold=0.5,
            )

            # Convert to findings
            for result in results:
                findings.append({
                    'data_class': self._map_entity_to_class(result.entity_type),
                    'start': result.start,
                    'end': result.end,
                    'confidence': float(result.score),
                    'reason': f"{result.entity_type} detected with {result.score:.2f} confidence",
                })

        except Exception as e:
            logger.error(f"Presidio detection error: {e}")

        return findings

    async def _detect_gliner(self, text: str) -> list[dict]:
        """Detect sensitive data using GLiNER."""
        findings = []

        try:
            if not self.gliner_model:
                return findings

            # Load model (lazy initialization)
            from gliner import GLiNER
            model = GLiNER.from_pretrained("xlm-roberta-large")

            # Define labels
            labels = [
                "PERSON",
                "EMAIL",
                "PHONE",
                "DOCUMENT",
                "IDENTIFICATION",
                "CONTACT",
            ]

            # Predict
            predictions = model.predict_entities(text, labels)

            # Convert to findings
            for pred in predictions:
                findings.append({
                    'data_class': self._map_entity_to_class(pred.label),
                    'start': pred['start'],
                    'end': pred['end'],
                    'confidence': float(pred['score']),
                    'reason': f"{pred.label} detected with {pred['score']:.2f} confidence",
                })

        except Exception as e:
            logger.error(f"GLiNER detection error: {e}")

        return findings

    def _map_entity_to_class(self, entity_type: str) -> str:
        """Map Presidio/GLiNER entity type to SAIGA data class."""
        entity_mapping = {
            "PERSON": "personal_data",
            "EMAIL_ADDRESS": "personal_data",
            "PHONE_NUMBER": "personal_data",
            "CREDIT_CARD": "credentials",
            "IP_ADDRESS": "credentials",
            "US_PASSPORT": "personal_data",
            "RUSSIAN_INN": "personal_data",
            "EMAIL": "personal_data",
            "PHONE": "personal_data",
            "DOCUMENT": "trade_secrets",
            "IDENTIFICATION": "personal_data",
            "CONTACT": "personal_data",
        }

        return entity_mapping.get(entity_type, "unknown")


# Global detector instance
_detector_instance: Optional[T2Detector] = None


def get_detector() -> T2Detector:
    """Get or create T2 detector instance."""
    global _detector_instance
    if _detector_instance is None:
        _detector_instance = T2Detector(language="en", use_gliner=True)
    return _detector_instance
