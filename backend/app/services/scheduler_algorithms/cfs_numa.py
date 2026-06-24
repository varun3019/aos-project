import random
from typing import Dict, List, Optional
from sqlalchemy.orm import Session
from app.models import ThreadMetric
from .base_algorithm import BaseSchedulerAlgorithm, SchedulerAnalysisResult


class CfsNumaScheduler(BaseSchedulerAlgorithm):
    """
    CFS-inspired NUMA-aware scheduler.

    Simulates the Linux CFS approach to NUMA balancing:
      - Tracks per-thread "load" (cpu_usage) as a proxy for vruntime delta.
      - Computes per-node load averages to detect imbalance.
      - For each thread, evaluates:
          remote_penalty: cost of remote memory accesses
          node_imbalance: how overloaded the source node is vs the average
          migration_cost: estimated penalty of moving the thread (cache cold)
      - Migrates when benefit exceeds cost.
    """

    name = "cfs_numa"

    def __init__(self, topology_service):
        super().__init__(topology_service)
        self._fairness_weight = 0.4
        self._remote_penalty_weight = 0.6
        self._migration_cost_base = 0.15
        self._imbalance_threshold = 10.0

    def analyze(
        self,
        metric: ThreadMetric,
        db: Session,
        node_loads: Dict[int, float],
        config: Dict,
    ) -> SchedulerAnalysisResult:
        topology = self.topology_service.get_topology()
        current_node = metric.current_node
        preferred_node = metric.preferred_node
        remote_ratio = metric.remote_access_ratio
        threshold = config.get("remote_access_threshold", 0.3)

        avg_node_load = sum(node_loads.values()) / max(len(node_loads), 1)
        source_load = node_loads.get(current_node, 50.0)

        remote_penalty = remote_ratio
        node_imbalance = max(0, source_load - avg_node_load) / max(avg_node_load, 1)

        migration_cost = self._migration_cost_base * (1.0 + remote_ratio)

        best_target = current_node
        best_benefit = 0.0
        best_reason = ""

        for target_node_data in topology:
            nid = target_node_data["node_id"]
            if nid == current_node:
                continue

            dest_load = node_loads.get(nid, 50.0)
            load_improvement = max(0, source_load - dest_load) / max(source_load, 1)

            if preferred_node is not None:
                pref_bonus = 0.2 if nid == preferred_node else 0.0
            else:
                pref_bonus = 0.0

            benefit = (
                self._remote_penalty_weight * remote_penalty
                + self._fairness_weight * node_imbalance
                + load_improvement
                + pref_bonus
                - migration_cost
            )

            if benefit > best_benefit:
                best_benefit = benefit
                best_target = nid
                best_reason = (
                    f"CFS: node_load={source_load:.0f}% avg={avg_node_load:.0f}% "
                    f"remote={remote_ratio:.0%} benefit={benefit:.2f}"
                )

        if best_benefit > self._imbalance_threshold / 100.0 and best_target != current_node:
            return SchedulerAnalysisResult(
                decision="migrate",
                reason=best_reason,
                confidence_score=min(round(0.5 + best_benefit, 2), 1.0),
                target_node=best_target,
                extra={"benefit": round(best_benefit, 4)},
            )

        if remote_ratio > threshold and preferred_node is not None and preferred_node != current_node:
            dest_load = node_loads.get(preferred_node, 50.0)
            if dest_load < source_load:
                return SchedulerAnalysisResult(
                    decision="migrate",
                    reason=f"CFS fallback: remote {remote_ratio:.0%} exceeds threshold. "
                           f"Node {preferred_node} load ({dest_load:.0f}) < Node {current_node} ({source_load:.0f}).",
                    confidence_score=0.7,
                    target_node=preferred_node,
                )

        return SchedulerAnalysisResult(
            decision="stay",
            reason=(
                f"CFS: thread adequately placed on Node {current_node} "
                f"(benefit={best_benefit:.3f}, remote={remote_ratio:.0%})"
            ),
            confidence_score=max(0.3, 1.0 - best_benefit),
            target_node=current_node,
        )
