from typing import Dict, List, Optional, Tuple
from sqlalchemy.orm import Session
from app.models import ThreadMetric


class SchedulerAnalysisResult:
    def __init__(
        self,
        decision: str,
        reason: str,
        confidence_score: float,
        target_node: Optional[int] = None,
        extra: Optional[Dict] = None,
    ):
        self.decision = decision
        self.reason = reason
        self.confidence_score = confidence_score
        self.target_node = target_node
        self.extra = extra or {}


class BaseSchedulerAlgorithm:
    name = "base"

    def __init__(self, topology_service):
        self.topology_service = topology_service

    def analyze(
        self,
        metric: ThreadMetric,
        db: Session,
        node_loads: Dict[int, float],
        config: Dict,
    ) -> SchedulerAnalysisResult:
        raise NotImplementedError

    def get_node_loads(self, db: Session) -> Dict[int, float]:
        from app.models import NumaNodeMetric
        topology = self.topology_service.get_topology()
        loads = {}
        for node in topology:
            nid = node["node_id"]
            latest = (
                db.query(NumaNodeMetric)
                .filter(NumaNodeMetric.node_id == nid)
                .order_by(NumaNodeMetric.timestamp.desc())
                .first()
            )
            if latest and latest.node_load > 0.1:
                loads[nid] = latest.node_load
            else:
                loads[nid] = 55.0 if nid == 0 else 25.0
        return loads

    def get_name(self) -> str:
        return self.name
