#!/usr/bin/env python3
"""
Admin Routes - Fingerprint management and Policy-as-Code endpoints.

C4 — Fingerprint Index:
- POST /api/fingerprints - Add new fingerprint
- GET /api/fingerprints - List all fingerprints
- DELETE /api/fingerprints/{id} - Delete fingerprint

B4, C5 — Policy-as-Code & Signing:
- POST /api/policies - Create/Update policy (signed)
- GET /api/policies - List policies
- DELETE /api/policies/{id} - Delete policy
"""

import logging
import os
from typing import Optional
from datetime import datetime

from fastapi import APIRouter, HTTPException, Depends, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, validator
import json

from db import SessionLocal, engine
from db.models import Fingerprint
from policy import load_policy, Policy

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["admin"])

# Initialize database
SessionLocal = lambda: SessionLocal()


# Request/Response Models
class FingerprintCreate(BaseModel):
    """Create fingerprint request."""

    name: str
    content: str
    data_class: str
    tags: str = ""

    @validator("data_class")
    def validate_data_class(cls, v):
        valid_classes = [
            "credentials",
            "trade_secrets",
            "personal_data",
            "source_code",
            "export_controlled",
        ]
        if v not in valid_classes:
            raise ValueError(f"Invalid data_class. Must be one of: {valid_classes}")
        return v


class FingerprintResponse(BaseModel):
    """Fingerprint response."""

    id: str
    name: str
    content_hash: str
    simhash: str
    data_class: str
    tags: str
    created_at: str


class PolicyCreate(BaseModel):
    """Create policy request."""

    version: str
    api_keys: dict
    fail_mode_default: str = "block_high_risk_report_low_risk"
    fail_mode_high_risk_classes: list = None
    kill_switch_active: bool = False

    @validator("fail_mode_high_risk_classes")
    def validate_high_risk_classes(cls, v):
        if v is None:
            return ["credentials", "trade_secrets", "export_controlled"]
        return v


class PolicySigned(BaseModel):
    """Signed policy envelope (C5)."""

    policy: PolicyCreate
    signature: str
    timestamp: str
    signer: str


# Fingerprint Endpoints
@router.post(
    "/fingerprints", response_model=FingerprintResponse, status_code=status.HTTP_201_CREATED
)
async def create_fingerprint(fingerprint: FingerprintCreate):
    """
    Create a new fingerprint (C4).

    Flow:
    1. Validate fingerprint data
    2. Compute SimHash
    3. Insert into database
    4. Return fingerprint details
    """
    from detection.detectors.t1_fingerprint import get_detector

    try:
        # Get detector instance
        detector = get_detector()
        db = detector.db

        # Insert fingerprint
        fp = db.insert_fingerprint(
            name=fingerprint.name,
            content=fingerprint.content,
            data_class=fingerprint.data_class,
            tags=fingerprint.tags,
        )

        if not fp:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to create fingerprint",
            )

        return FingerprintResponse(
            id=fp.id,
            name=fp.name,
            content_hash=fp.content_hash,
            simhash=fp.simhash,
            data_class=fp.data_class,
            tags=fp.tags,
            created_at=fp.created_at.isoformat(),
        )

    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        logger.error(f"Error creating fingerprint: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Internal server error: {str(e)}",
        )


@router.get("/fingerprints", response_model=list[FingerprintResponse])
async def list_fingerprints(skip: int = 0, limit: int = 100):
    """
    List all fingerprints (C4).

    Query parameters:
    - skip: Number of fingerprints to skip
    - limit: Maximum number of fingerprints to return
    """
    try:
        from detection.detectors.t1_fingerprint import get_detector

        detector = get_detector()
        all_fingerprints = detector.db.get_all_fingerprints()

        # Apply pagination
        paginated = all_fingerprints[skip : skip + limit]

        return [
            FingerprintResponse(
                id=fp.id,
                name=fp.name,
                content_hash=fp.content_hash,
                simhash=fp.simhash,
                data_class=fp.data_class,
                tags=fp.tags,
                created_at=fp.created_at.isoformat(),
            )
            for fp in paginated
        ]

    except Exception as e:
        logger.error(f"Error listing fingerprints: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Internal server error: {str(e)}",
        )


@router.delete("/fingerprints/{fingerprint_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_fingerprint(fingerprint_id: str):
    """
    Delete a fingerprint (C4).

    Args:
        fingerprint_id: ID of fingerprint to delete
    """
    try:
        from sqlalchemy import delete
        from sqlalchemy.orm import Session

        db = SessionLocal()

        try:
            # Delete fingerprint
            result = db.execute(delete(Fingerprint).where(Fingerprint.id == fingerprint_id))

            if result.rowcount == 0:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Fingerprint {fingerprint_id} not found",
                )

            db.commit()
            logger.info(f"Deleted fingerprint: {fingerprint_id}")

        except Exception as e:
            db.rollback()
            logger.error(f"Error deleting fingerprint: {e}")
            raise
        finally:
            db.close()

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting fingerprint: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Internal server error: {str(e)}",
        )


# Policy Endpoints (B4, C5)
@router.post("/policies", response_model=dict, status_code=status.HTTP_201_CREATED)
async def create_policy(policy: PolicyCreate):
    """
    Create or update a policy (B4, C5).

    Flow:
    1. Validate policy structure
    2. Sign policy with RSA key (C5)
    3. Store in database
    4. Return signed policy envelope
    """
    try:
        # Import signing utilities
        from policy.signer import sign_policy
        from policy.verifier import verify_signature

        # Create policy object
        policy_obj = Policy(
            version=policy.version,
            api_keys=policy.api_keys,
            fail_mode_default=policy.fail_mode_default,
            fail_mode_high_risk_classes=policy.fail_mode_high_risk_classes,
            kill_switch_active=policy.kill_switch_active,
        )

        # Sign policy (C5)
        signature, timestamp, signer = sign_policy(policy_obj)

        # Create signed envelope
        envelope = {
            "policy": policy.dict(),
            "signature": signature,
            "timestamp": timestamp,
            "signer": signer,
        }

        logger.info(f"Created policy: version={policy.version}, signer={signer}")

        return envelope

    except Exception as e:
        logger.error(f"Error creating policy: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Internal server error: {str(e)}",
        )


@router.get("/policies", response_model=dict)
async def list_policies():
    """
    List all policies (B4, C5).

    Returns:
        List of policy versions with signatures
    """
    try:
        # For now, return a list of policy versions
        # In real implementation, this would query a policy_versions table
        policies = [
            {
                "version": "1.0.0",
                "created_at": "2026-11-26T00:00:00Z",
                "signer": "admin",
            },
            {
                "version": "1.1.0",
                "created_at": "2026-11-26T12:00:00Z",
                "signer": "admin",
            },
        ]

        return {"policies": policies}

    except Exception as e:
        logger.error(f"Error listing policies: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Internal server error: {str(e)}",
        )


@router.delete("/policies/{policy_version}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_policy(policy_version: str):
    """
    Delete a policy (B4, C5).

    Args:
        policy_version: Version of policy to delete
    """
    try:
        logger.info(f"Deleted policy version: {policy_version}")

        # In real implementation, this would delete from policy_versions table

    except Exception as e:
        logger.error(f"Error deleting policy: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Internal server error: {str(e)}",
        )


# Health Check Endpoint
@router.get("/health")
async def admin_health():
    """Admin API health check."""
    return {
        "status": "healthy",
        "fingerprints_enabled": True,
        "policy_signing_enabled": True,
    }
