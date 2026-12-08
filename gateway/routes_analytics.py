import os

#!/usr/bin/env python3
"""
Analytics Routes - Aggregation queries for detection analytics (B5).

B5 — Advanced Analytics Dashboard:
- Detections over time (hourly/daily)
- Top data classes leaked
- False positive rate trend
- User/key breakdown
"""

import logging
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

logger = logging.getLogger(__name__)

# Database connection string
_ASYNC_URL = os.getenv("DATABASE_URL", "")
_DB_URL_ENV = os.getenv("EVENTS_DB_URL", "")
if _DB_URL_ENV:
    DB_URL = _DB_URL_ENV
    if DB_URL.startswith("postgresql://"):
        DB_URL = DB_URL.replace("postgresql://", "postgresql+psycopg2://", 1)
elif _ASYNC_URL:
    DB_URL = _ASYNC_URL.replace("+asyncpg", "").replace("postgresql://", "postgresql+psycopg2://")
else:
    DB_URL = "postgresql+psycopg2://saiga:saiga@localhost:5432/saiga"


class AnalyticsAggregator:
    """Aggregator for analytics queries."""

    def __init__(self):
        self.engine = create_engine(DB_URL)
        self.Session = sessionmaker(bind=self.engine)

    def get_detections_over_time(
        self, period: str = "hourly", days: int = 7
    ) -> List[Dict[str, Any]]:
        """
        Get detections over time (B5).

        Args:
            period: Time period - 'hourly' or 'daily'
            days: Number of days to look back

        Returns:
            List of {timestamp, detection_count} tuples
        """
        try:
            session = self.Session()

            if period == "hourly":
                # Group by hour
                query = text("""
                    SELECT
                        DATE_TRUNC('hour', created_at) as timestamp,
                        COUNT(*) as detection_count
                    FROM decisions
                    WHERE created_at >= NOW() - INTERVAL :days days
                    GROUP BY DATE_TRUNC('hour', created_at)
                    ORDER BY timestamp
                """)
            else:
                # Group by day
                query = text("""
                    SELECT
                        DATE_TRUNC('day', created_at) as timestamp,
                        COUNT(*) as detection_count
                    FROM decisions
                    WHERE created_at >= NOW() - INTERVAL :days days
                    GROUP BY DATE_TRUNC('day', created_at)
                    ORDER BY timestamp
                """)

            results = session.execute(query, {"days": days})

            analytics = []
            for row in results:
                analytics.append(
                    {
                        "timestamp": row[0].isoformat() if row[0] else None,
                        "detection_count": row[1],
                    }
                )

            session.close()
            return analytics

        except Exception as e:
            logger.error(f"Error getting detections over time: {e}")
            return []

    def get_top_data_classes(self, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Get top data classes by detection count (B5).

        Args:
            limit: Maximum number of classes to return

        Returns:
            List of {data_class, count} tuples
        """
        try:
            session = self.Session()

            query = text("""
                SELECT
                    f.data_class,
                    COUNT(*) as count
                FROM findings f
                JOIN decisions d ON f.decision_id = d.decision_id
                WHERE d.created_at >= NOW() - INTERVAL '30 days'
                GROUP BY f.data_class
                ORDER BY count DESC
                LIMIT :limit
            """)

            results = session.execute(query, {"limit": limit})

            analytics = []
            for row in results:
                analytics.append(
                    {
                        "data_class": row[0],
                        "count": row[1],
                    }
                )

            session.close()
            return analytics

        except Exception as e:
            logger.error(f"Error getting top data classes: {e}")
            return []

    def get_false_positive_rate(self, days: int = 7) -> Dict[str, Any]:
        """
        Get false positive rate trend (B5).

        Args:
            days: Number of days to look back

        Returns:
            Dictionary with false positive rate metrics
        """
        try:
            session = self.Session()

            # Total detections
            total_query = text("""
                SELECT COUNT(*) as total
                FROM decisions
                WHERE created_at >= NOW() - INTERVAL :days days
            """)

            # False positive rate (rate of 'warn' actions)
            fp_query = text("""
                SELECT
                    COUNT(*) as false_positives,
                    COUNT(*) * 100.0 / (SELECT COUNT(*) FROM decisions WHERE created_at >= NOW() - INTERVAL :days days) as fp_rate
                FROM decisions
                WHERE created_at >= NOW() - INTERVAL :days days
                AND action = 'warn'
            """)

            total_result = session.execute(total_query, {"days": days})
            total = total_result.fetchone()[0]

            fp_result = session.execute(fp_query, {"days": days})
            fp_row = fp_result.fetchone()

            false_positives = fp_row[0] if fp_row else 0
            fp_rate = fp_row[1] if fp_row else 0

            session.close()

            return {
                "total_detections": total,
                "false_positives": false_positives,
                "false_positive_rate_percent": round(fp_rate, 2),
                "days": days,
            }

        except Exception as e:
            logger.error(f"Error getting false positive rate: {e}")
            return {
                "total_detections": 0,
                "false_positives": 0,
                "false_positive_rate_percent": 0.0,
                "days": days,
            }

    def get_user_key_breakdown(self, days: int = 7) -> List[Dict[str, Any]]:
        """
        Get detection breakdown by user/key (B5).

        Args:
            days: Number of days to look back

        Returns:
            List of {user_key, detection_count, action breakdown} tuples
        """
        try:
            session = self.Session()

            query = text("""
                SELECT
                    d.tenant_id,
                    d.action,
                    COUNT(*) as count
                FROM decisions d
                WHERE d.created_at >= NOW() - INTERVAL :days days
                GROUP BY d.tenant_id, d.action
                ORDER BY d.tenant_id, d.action
            """)

            results = session.execute(query, {"days": days})

            breakdown = {}
            for row in results:
                tenant_id = row[0]
                action = row[1]
                count = row[2]

                if tenant_id not in breakdown:
                    breakdown[tenant_id] = {
                        "user_key": tenant_id,
                        "detection_count": 0,
                        "action_breakdown": {},
                    }

                breakdown[tenant_id]["detection_count"] += count
                breakdown[tenant_id]["action_breakdown"][action] = count

            session.close()

            return list(breakdown.values())

        except Exception as e:
            logger.error(f"Error getting user/key breakdown: {e}")
            return []

    def get_detection_trend(self, days: int = 30) -> List[Dict[str, Any]]:
        """
        Get detection trend over time (B5).

        Args:
            days: Number of days to look back

        Returns:
            List of {date, detections, false_positives, true_positives} tuples
        """
        try:
            session = self.Session()

            query = text("""
                SELECT
                    DATE_TRUNC('day', d.created_at) as date,
                    COUNT(*) as detections,
                    SUM(CASE WHEN d.action = 'warn' THEN 1 ELSE 0 END) as false_positives,
                    SUM(CASE WHEN d.action = 'block' THEN 1 ELSE 0 END) as true_positives
                FROM decisions d
                WHERE d.created_at >= NOW() - INTERVAL :days days
                GROUP BY DATE_TRUNC('day', d.created_at)
                ORDER BY date
            """)

            results = session.execute(query, {"days": days})

            analytics = []
            for row in results:
                analytics.append(
                    {
                        "date": row[0].isoformat() if row[0] else None,
                        "detections": row[1],
                        "false_positives": row[2],
                        "true_positives": row[3],
                    }
                )

            session.close()
            return analytics

        except Exception as e:
            logger.error(f"Error getting detection trend: {e}")
            return []


# Global aggregator instance
_aggregator_instance: Optional[AnalyticsAggregator] = None


def get_aggregator() -> AnalyticsAggregator:
    """Get or create analytics aggregator instance."""
    global _aggregator_instance
    if _aggregator_instance is None:
        _aggregator_instance = AnalyticsAggregator()
    return _aggregator_instance


# Test function
if __name__ == "__main__":
    # Initialize database
    aggregator = get_aggregator()

    # Test detections over time
    print("Detections over time (hourly, last 24h):")
    hourly = aggregator.get_detections_over_time(period="hourly", days=1)
    for item in hourly:
        print(f"  {item['timestamp']}: {item['detection_count']} detections")

    # Test top data classes
    print("\nTop data classes (last 30 days):")
    top_classes = aggregator.get_top_data_classes(limit=5)
    for item in top_classes:
        print(f"  {item['data_class']}: {item['count']} detections")

    # Test false positive rate
    print("\nFalse positive rate (last 7 days):")
    fp_rate = aggregator.get_false_positive_rate(days=7)
    print(f"  Total detections: {fp_rate['total_detections']}")
    print(f"  False positives: {fp_rate['false_positives']}")
    print(f"  False positive rate: {fp_rate['false_positive_rate_percent']}%")

    # Test user/key breakdown
    print("\nUser/Key breakdown (last 7 days):")
    breakdown = aggregator.get_user_key_breakdown(days=7)
    for item in breakdown:
        print(f"  {item['user_key']}: {item['detection_count']} detections")
        print(f"    Actions: {item['action_breakdown']}")

    # Test detection trend
    print("\nDetection trend (last 7 days):")
    trend = aggregator.get_detection_trend(days=7)
    for item in trend:
        print(
            f"  {item['date']}: {item['detections']} detections "
            f"(FP: {item['false_positives']}, TP: {item['true_positives']})"
        )
