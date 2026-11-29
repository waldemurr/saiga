#!/usr/bin/env python3
"""
Merge feedback into corpus (C1 - Feedback Loop & Corpus Tuning).

This script processes feedback entries and merges them into the corpus
for improving detection models.

Usage:
    python scripts/merge_feedback_to_corpus.py --feedback-dir feedback/ --corpus-dir corpus/v0
"""

import argparse
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any


def load_feedback(feedback_dir: str) -> List[Dict[str, Any]]:
    """
    Load all feedback entries from feedback directory.

    Args:
        feedback_dir: Directory containing feedback JSON files

    Returns:
        List of feedback entries
    """
    feedback_entries = []

    if not os.path.exists(feedback_dir):
        print(f"Warning: Feedback directory not found: {feedback_dir}")
        return feedback_entries

    for filename in os.listdir(feedback_dir):
        if filename.endswith(".json"):
            filepath = os.path.join(feedback_dir, filename)
            try:
                with open(filepath, 'r', encoding='utf-8') as f:
                    entry = json.load(f)
                    feedback_entries.append(entry)
            except Exception as e:
                print(f"Error loading feedback {filename}: {e}")

    return feedback_entries


def filter_high_confidence_feedback(feedback_entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Filter feedback entries with high or medium confidence (C1).

    Args:
        feedback_entries: List of feedback entries

    Returns:
        Filtered list of feedback entries
    """
    high_confidence = [
        entry for entry in feedback_entries
        if entry.get("confidence") in ["high", "medium"]
    ]

    return high_confidence


def merge_feedback_to_corpus(
    feedback_entries: List[Dict[str, Any]],
    corpus_dir: str,
    version: str = "0.1.0",
) -> Dict[str, Any]:
    """
    Merge high-confidence feedback into corpus.

    Args:
        feedback_entries: List of feedback entries
        corpus_dir: Corpus directory
        version: Corpus version

    Returns:
        Merge statistics
    """
    stats = {
        "total_feedback": len(feedback_entries),
        "high_confidence": 0,
        "merged": 0,
        "not_merged": 0,
        "errors": [],
    }

    # Create corpus version directory if it doesn't exist
    corpus_version_dir = os.path.join(corpus_dir, version)
    os.makedirs(corpus_version_dir, exist_ok=True)

    # Merge false positives into training data
    false_positives_dir = os.path.join(corpus_version_dir, "false_positives")
    os.makedirs(false_positives_dir, exist_ok=True)

    for entry in feedback_entries:
        confidence = entry.get("confidence", "").lower()

        # Only merge high/medium confidence feedback
        if confidence not in ["high", "medium"]:
            stats["not_merged"] += 1
            continue

        stats["high_confidence"] += 1

        # Get the original finding
        finding = entry.get("finding", {})

        # Create a training example from the feedback
        training_example = {
            "id": entry.get("id"),
            "timestamp": entry.get("timestamp"),
            "request_id": entry.get("request_id"),
            "session_id": entry.get("session_id"),
            "feedback": entry.get("feedback"),
            "finding": finding,
            "metadata": {
                "source": "feedback",
                "confidence": confidence,
            }
        }

        # Save to false_positives directory (or appropriate category)
        output_file = os.path.join(false_positives_dir, f"{entry.get('id')}.json")
        try:
            with open(output_file, 'w', encoding='utf-8') as f:
                json.dump(training_example, f, indent=2)
            stats["merged"] += 1
        except Exception as e:
            stats["errors"].append(f"{entry.get('id')}: {e}")

    return stats


def create_merge_report(stats: Dict[str, Any], output_file: str = None) -> str:
    """
    Create a merge report with statistics.

    Args:
        stats: Merge statistics
        output_file: Optional output file path

    Returns:
        Report string
    """
    timestamp = datetime.utcnow().isoformat()

    report = f"""
# Feedback Merge Report

**Generated:** {timestamp}

## Statistics

- Total feedback entries: {stats['total_feedback']}
- High/medium confidence: {stats['high_confidence']}
- Successfully merged: {stats['merged']}
- Not merged (low confidence): {stats['not_merged']}
- Errors: {len(stats['errors'])}

## Merged Feedback Entries

"""

    if stats['errors']:
        report += "### Errors\n\n"
        for error in stats['errors']:
            report += f"- {error}\n"
        report += "\n"

    if output_file:
        with open(output_file, 'w', encoding='utf-8') as f:
            f.write(report)
        print(f"Report saved to: {output_file}")

    return report


def main():
    parser = argparse.ArgumentParser(
        description="Merge feedback into corpus (C1 - Feedback Loop & Corpus Tuning)"
    )
    parser.add_argument(
        "--feedback-dir",
        default="feedback",
        help="Directory containing feedback JSON files (default: feedback/)"
    )
    parser.add_argument(
        "--corpus-dir",
        default="corpus",
        help="Corpus directory (default: corpus/)"
    )
    parser.add_argument(
        "--version",
        default="v0",
        help="Corpus version (default: v0)"
    )
    parser.add_argument(
        "--output",
        help="Output report file path"
    )

    args = parser.parse_args()

    print(f"Loading feedback from: {args.feedback_dir}")
    feedback_entries = load_feedback(args.feedback_dir)
    print(f"Loaded {len(feedback_entries)} feedback entries")

    print("\nFiltering high/medium confidence feedback...")
    high_confidence = filter_high_confidence_feedback(feedback_entries)
    print(f"Found {len(high_confidence)} high/medium confidence entries")

    print("\nMerging into corpus...")
    stats = merge_feedback_to_corpus(
        feedback_entries,
        args.corpus_dir,
        args.version,
    )
    print(f"Merged {stats['merged']} entries")

    print("\nGenerating report...")
    report = create_merge_report(stats, args.output)
    print(report)

    print("\n✓ Feedback merge complete!")


if __name__ == "__main__":
    main()
