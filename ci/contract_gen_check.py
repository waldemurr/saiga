#!/usr/bin/env python3
"""
Contract Generation Check - Verify generated code matches committed code.
CI fails if generated code differs from committed code (A2 - single deployment).
"""

import subprocess
import sys
import tempfile
from pathlib import Path

CORPUS_DIR = Path(__file__).parent.parent / "contracts" / "v0"
GENERATED_FILE = CORPUS_DIR.parent / "types.py"


def generate_contracts():
    """Generate contracts from JSON Schema."""
    tools_dir = CORPUS_DIR / "tools"
    generate_script = tools_dir / "generate_types.py"

    if not generate_script.exists():
        print("Error: generate_types.py not found")
        return False

    print(f"Generating contracts from {CORPUS_DIR}...")
    result = subprocess.run(
        ["python", str(generate_script)],
        cwd=str(CORPUS_DIR),
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        print(f"Error generating contracts:\n{result.stderr}")
        return False

    print(f"Generated contracts to {GENERATED_FILE}")
    return True


def check_generated_code():
    """Check if generated code matches committed code."""
    print("Checking generated code against committed code...")

    if not GENERATED_FILE.exists():
        print(f"Error: {GENERATED_FILE} not found")
        return False

    # Get the committed version
    committed = subprocess.run(
        ["git", "show", "HEAD:types.py"],
        capture_output=True,
        text=True,
    )

    if committed.returncode != 0:
        print(f"Error reading committed code:\n{committed.stderr}")
        return False

    # Get the generated version
    generated = GENERATED_FILE.read_text()

    if generated == committed.stdout:
        print("✅ Generated code matches committed code")
        return True
    else:
        print("❌ Generated code differs from committed code")
        print("\nDifferences:")
        print("Use 'git diff types.py' to see changes")
        return False


def main():
    """Main entry point."""
    # Generate contracts
    if not generate_contracts():
        sys.exit(1)

    # Check if generated code matches committed
    if not check_generated_code():
        sys.exit(1)

    print("\n✅ Contract generation check passed!")
    sys.exit(0)


if __name__ == "__main__":
    main()
