from typing import Dict
from sqlalchemy.orm import Session
from app.models import ThreadMetric
from .base_algorithm import BaseSchedulerAlgorithm, SchedulerAnalysisResult


class SimpleThresholdScheduler(BaseSchedulerAlgorithm):
    """
    Simple threshold-based NUMA scheduler.

    Migrates a thread when:
      1. remote_access_ratio exceeds the configured threshold AND
      2. the thread is not already on its preferred node AND
      3. the destination node has lower load than the source node.
    """

    name = "simple_threshold"

    def analyze(
        self,
        metric: ThreadMetric,
        db: Session,
        node_loads: Dict[int, float],
        config: Dict,
    ) -> SchedulerAnalysisResult:
        current_node = metric.current_node
        preferred_node = metric.preferred_node
        remote_ratio = metric.remote_access_ratio
        threshold = config.get("remote_access_threshold", 0.3)

        source_load = node_loads.get(current_node, 50.0)
        dest_load = node_loads.get(preferred_node, 50.0) if preferred_node is not None else source_load

        threshold_breached = remote_ratio > threshold

        if threshold_breached and preferred_node is not None and preferred_node != current_node:
            if dest_load < source_load:
                confidence = min(round(0.5 + 0.2 + 0.2 + min(remote_ratio, 0.3), 2), 1.0)
                return SchedulerAnalysisResult(
                    decision="migrate",
                    reason=(
                        f"Remote access ratio {remote_ratio:.0%} exceeds threshold "
                        f"{threshold:.0%}. Node {preferred_node} load ({dest_load:.0f}) "
                        f"< Node {current_node} ({source_load:.0f})."
                    ),
                    confidence_score=confidence,
                    target_node=preferred_node,
                )
            return SchedulerAnalysisResult(
                decision="stay",
                reason=(
                    f"Remote access ratio {remote_ratio:.0%} exceeds threshold "
                    f"but destination Node {preferred_node} is overloaded "
                    f"({dest_load:.0f} vs {source_load:.0f})."
                ),
                confidence_score=0.4,
                target_node=current_node,
            )

        if threshold_breached:
            return SchedulerAnalysisResult(
                decision="stay",
                reason=(
                    f"Remote access ratio {remote_ratio:.0%} exceeds threshold "
                    f"but thread already on preferred Node {current_node}."
                ),
                confidence_score=0.5,
                target_node=current_node,
            )

        return SchedulerAnalysisResult(
            decision="stay",
            reason=f"Thread {metric.tid} adequately placed on Node {current_node}",
            confidence_score=0.8,
            target_node=current_node,
        )
