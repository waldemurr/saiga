"""T2 detectors using Presidio and GLiNER for multilingual NER."""

import logging
import time
from typing import List, Dict, Optional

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
            r"\b[0-9]{4}\s*[0-9]{6}\b",  # Format: XXXX XXXXXX (simplified)
            0.9,
        ),
        Pattern(
            "inn",
            r"\b[0-9]{10,12}\b",  # Russian INN (10-12 digits)
            0.9,
        ),
        Pattern(
            "email",
            r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b",
            0.85,
        ),
        Pattern(
            "phone",
            r"\b(\+?7|8)?[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}\b",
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


class LazyModelLoader:
    """Lazy loader for GLiNER model to ensure startup time < 5s (C2)."""

    def __init__(self, model_name: str = "xlm-roberta-large"):
        """
        Initialize lazy loader.

        Args:
            model_name: GLiNER model name
        """
        self.model_name = model_name
        self._model = None
        self._load_time = None
        self._load_lock = None

    async def load(self):
        """Load model (lazy initialization)."""
        if self._model is not None:
            return  # Already loaded

        if self._load_lock is None:
            self._load_lock = asyncio.Lock()

        async with self._load_lock:
            # Double-check after acquiring lock
            if self._model is not None:
                return

            logger.info(f"Loading GLiNER model: {self.model_name}")
            start_time = time.time()

            try:
                from gliner import GLiNER

                self._model = GLiNER.from_pretrained(self.model_name)
                self._load_time = time.time() - start_time
                logger.info(f"GLiNER model loaded in {self._load_time:.1f}s (target: < 5s per C2)")
            except Exception as e:
                logger.error(f"Failed to load GLiNER model: {e}")
                self._model = None
                raise

    @property
    def model(self):
        """Get model (lazy load)."""
        if self._model is None:
            raise RuntimeError("Model not loaded. Call load() first.")
        return self._model

    @property
    def load_time(self) -> Optional[float]:
        """Get model load time."""
        return self._load_time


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

        # GLiNER lazy loader (C2 - Performance Optimization)
        self.gliner_loader = LazyModelLoader(model_name=model_name)
        if use_gliner:
            logger.info(f"T2 detector initialized with GLiNER lazy loader for {language}")
        else:
            logger.info(f"T2 detector initialized with Presidio only for {language}")

    async def detect(
        self,
        text: str,
        detector_version: str,
        request_id: str,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> list[Finding]:
        """
        Run T2 detection on text with optional session history (D1).

        Args:
            text: Text to analyze
            detector_version: Detector version
            request_id: Request ID for logging
            history: Previous messages for context-aware detection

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
            gliner_findings = await self._detect_gliner(text, history=history)
            findings.extend(gliner_findings)

        # Calculate latency
        latency_ms = (time.time() - start_time) * 1000

        # Create evidence reference (hash of text)
        import hashlib

        evidence_ref = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

        # Convert findings to Finding objects
        finding_objects = []
        for finding in findings:
            finding_objects.append(
                Finding(
                    id=f"find_{request_id[:20]}_{len(finding_objects)}",
                    data_class=finding["data_class"],
                    detector="t2",
                    detector_version=detector_version,
                    confidence=finding["confidence"],
                    spans=[Span(start=finding["start"], end=finding["end"])],
                    reason=finding["reason"],
                    evidence_ref=evidence_ref,
                )
            )

        logger.info(
            f"T2 detection complete: {len(finding_objects)} findings, "
            f"latency={latency_ms:.1f}ms, request={request_id}, history={len(history) if history else 0}"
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
                findings.append(
                    {
                        "data_class": self._map_entity_to_class(result.entity_type),
                        "start": result.start,
                        "end": result.end,
                        "confidence": float(result.score),
                        "reason": f"{result.entity_type} detected with {result.score:.2f} confidence",
                    }
                )

        except Exception as e:
            logger.error(f"Presidio detection error: {e}")

        return findings

    async def _detect_gliner(
        self, text: str, history: Optional[List[Dict[str, str]]] = None
    ) -> list[dict]:
        """
        Detect sensitive data using GLiNER with optional history (D1).

        Args:
            text: Text to analyze
            history: Previous messages for context-aware detection

        Returns:
            List of findings
        """
        findings = []

        try:
            # Load model lazily (C2 - Performance Optimization)
            await self.gliner_loader.load()
            model = self.gliner_loader.model

            # Use torch.no_grad() for performance optimization (C2)
            import torch

            with torch.no_grad():
                # Define labels
                labels = [
                    "PERSON",
                    "EMAIL",
                    "PHONE",
                    "DOCUMENT",
                    "IDENTIFICATION",
                    "CONTACT",
                ]

                # Prepare input text (current + history for context-aware detection)
                input_text = text
                if history:
                    # Combine history and current message
                    history_text = "\n".join(
                        [
                            f"{msg['role'].upper()}: {msg['content']}"
                            for msg in history[-5:]  # Last 5 messages for context
                        ]
                    )
                    input_text = f"{history_text}\nUSER: {text}"

                # Predict
                predictions = model.predict_entities(input_text, labels)

                # Convert to findings (only for current message, not history)
                current_message_start = len(history_text) if history else 0

                for pred in predictions:
                    # Check if prediction is within current message
                    if pred["start"] >= current_message_start:
                        findings.append(
                            {
                                "data_class": self._map_entity_to_class(pred.label),
                                "start": pred["start"],
                                "end": pred["end"],
                                "confidence": float(pred["score"]),
                                "reason": f"{pred.label} detected with {pred['score']:.2f} confidence",
                            }
                        )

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
