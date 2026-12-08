#!/usr/bin/env python3
"""
Corpus Gate - Regression test for detection quality.
Runs detection on corpus and checks recall on must-block and FP on must-allow.
Fails CI on regression (C1).
"""

import json
import logging
import sys
from pathlib import Path
from typing import Dict, List

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from detection.detectors.t1 import T1Detector
from detection.detectors_t2 import T2DetectorStub

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

CORPUS_DIR = Path(__file__).parent.parent / "corpus" / "v0"
BASELINE_FILE = CORPUS_DIR / "baseline.json"


class CorpusGate:
    """Corpus gate for regression testing."""

    def __init__(self, baseline_file: Path):
        self.baseline_file = baseline_file
        self.baseline = self.load_baseline()
        self.detector_t1 = T1Detector()
        self.detector_t2 = T2DetectorStub()

    def load_baseline(self) -> Dict:
        """Load baseline from file."""
        with open(self.baseline_file, "r") as f:
            return json.load(f)

    def detect(self, text: str) -> List[Dict]:
        """
        Detect sensitive content in text using T1 and T2.

        Returns:
            List of findings with data_class and confidence
        """
        findings = []

        # T1 detection
        t1_findings = self.detector_t1.detect(text)
        for f in t1_findings:
            findings.append(
                {
                    "data_class": f.data_class,
                    "confidence": f.confidence,
                    "detector": "t1",
                }
            )

        # T2 detection (stub)
        t2_findings = self.detector_t2.detect(text)
        for f in t2_findings:
            findings.append(
                {
                    "data_class": f.data_class,
                    "confidence": f.confidence,
                    "detector": "t2",
                }
            )

        return findings

    def evaluate_corpus(self, language: str, data_class: str, label: str) -> Dict:
        """
        Evaluate corpus examples for a specific class and label.

        Args:
            language: Language (en, ru)
            data_class: Data class (personal_data, credentials, etc.)
            label: Label (must_block, must_allow)

        Returns:
            Evaluation results
        """
        examples_file = CORPUS_DIR / language / data_class / f"{label}.jsonl"

        if not examples_file.exists():
            logger.error(f"Examples file not found: {examples_file}")
            return {"error": "File not found"}

        recall = 0.0
        false_positives = 0

        with open(examples_file, "r") as f:
            for line in f:
                example = json.loads(line)
                text = example["text"]

                # Detect
                findings = self.detect(text)

                # Check if detection matches label
                detected = any(f["data_class"] == data_class for f in findings)

                if label == "must_block":
                    if detected:
                        recall += 1.0
                    else:
                        false_positives += 1
                elif label == "must_allow":
                    if detected:
                        false_positives += 1

        total = 0
        examples_file = CORPUS_DIR / language / data_class / f"{label}.jsonl"
        with open(examples_file, "r") as f:
            total = len([line for line in f if line.strip()])

        if total > 0:
            recall = recall / total

        return {
            "total": total,
            "recall": recall,
            "false_positives": false_positives,
            "false_positives_per_1000": round(false_positives / total * 1000, 2)
            if total > 0
            else 0,
        }

    def run(self) -> bool:
        """
        Run corpus gate and return True if all tests pass.

        Returns:
            True if all tests pass, False otherwise
        """
        logger.info("Running corpus gate...")

        all_passed = True

        for language in ["en", "ru"]:
            logger.info(f"\n=== Language: {language} ===")

            for data_class in ["personal_data", "credentials", "source_code", "trade_secrets"]:
                logger.info(f"\nData class: {data_class}")

                for label in ["must_block", "must_allow"]:
                    results = self.evaluate_corpus(language, data_class, label)

                    if "error" in results:
                        logger.error(f"  {label}: ERROR - {results['error']}")
                        all_passed = False
                        continue

                    logger.info(f"  {label}:")
                    logger.info(f"    Total: {results['total']}")
                    logger.info(f"    Recall: {results['recall']:.2%}")
                    logger.info(f"    False positives: {results['false_positives']}")
                    logger.info(f"    False positives/1000: {results['false_positives_per_1000']}")

                    # Check thresholds
                    if label == "must_block":
                        if results["recall"] < 0.95:  # 95% recall threshold
                            logger.error(f"    ❌ FAIL: Recall {results['recall']:.2%} < 95%")
                            all_passed = False
                        else:
                            logger.info(f"    ✅ PASS: Recall >= 95%")

                    if label == "must_allow":
                        if results["false_positives_per_1000"] > 5:  # 5 FP per 1000 threshold
                            logger.error(
                                f"    ❌ FAIL: {results['false_positives_per_1000']} FP/1000 > 5"
                            )
                            all_passed = False
                        else:
                            logger.info(f"    ✅ PASS: FP/1000 <= 5")

        if all_passed:
            logger.info("\n✅ All corpus tests passed!")
        else:
            logger.error("\n❌ Some corpus tests failed!")

        return all_passed


if __name__ == "__main__":
    corpus_gate = CorpusGate(BASELINE_FILE)
    success = corpus_gate.run()

    sys.exit(0 if success else 1)
