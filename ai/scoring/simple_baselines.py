"""초기 평가 baseline의 검증 OD에서 단순 정렬 기준선의 NDCG@3를 계산한다.

train.py의 `_group_holdout_metrics`와 같은 규칙(프로필별 SHA-256 순서의 앞 20% OD)으로
검증 OD를 고르고, 다음 기준선과 저장된 모델 metadata의 NDCG@3를 나란히 출력한다.

- random: 후보 순서를 모든 순열로 바꿨을 때의 기대 NDCG@3
- shortest_time: 총 소요시간이 짧은 순
- fewest_transfers: 환승이 적은 순, 같으면 소요시간이 짧은 순
- shortest_walk: 도보 거리가 짧은 순
"""

from __future__ import annotations

import hashlib
import itertools
import json
from pathlib import Path

import numpy as np
from sklearn.metrics import ndcg_score

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
RUN_DIR = DATA_DIR / "training" / "bootstrap_baseline"
METADATA = DATA_DIR / "rankers.bootstrap-baseline.metadata.json"


def _ndcg(truth: np.ndarray, score: np.ndarray) -> float:
    return float(ndcg_score([truth], [score], k=min(3, len(truth))))


def _expected_random(truth: np.ndarray) -> float:
    values = []
    for order in itertools.permutations(range(len(truth))):
        score = np.empty(len(truth))
        score[list(order)] = np.arange(len(truth), 0, -1)
        values.append(_ndcg(truth, score))
    return float(np.mean(values))


def _load() -> list[dict]:
    features = {}
    for line in (RUN_DIR / "route_features.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        features[(row["group_id"], row["route_id"])] = row
    merged = []
    for line in (RUN_DIR / "evaluation_labels.jsonl").read_text(encoding="utf-8").splitlines():
        label = json.loads(line)
        snapshot = features[(label["group_id"], label["route_id"])]
        merged.append({**snapshot["features"], **label, "holdout_group_id": snapshot["holdout_group_id"]})
    return merged


def main() -> None:
    rows = _load()
    metadata = json.loads(METADATA.read_text(encoding="utf-8"))
    result = {}
    for profile in sorted({row["profile"] for row in rows}):
        profile_rows = [row for row in rows if row["profile"] == profile]
        holdouts = sorted(
            {row["holdout_group_id"] for row in profile_rows},
            key=lambda value: hashlib.sha256(f"{profile}:{value}".encode()).hexdigest(),
        )
        validation = set(holdouts[: max(1, round(len(holdouts) * 0.2))])
        groups: dict[str, list[dict]] = {}
        for row in profile_rows:
            if row["holdout_group_id"] in validation:
                groups.setdefault(row["group_id"], []).append(row)
        scores = {"random": [], "shortest_time": [], "fewest_transfers": [], "shortest_walk": []}
        for candidates in groups.values():
            truth = np.array([float(c["relevance"]) for c in candidates])
            duration = np.array([float(c["total_duration_min"]) for c in candidates])
            transfers = np.array([float(c["transfer_count"]) for c in candidates])
            walk = np.array([float(c["walk_distance_m"]) for c in candidates])
            scores["random"].append(_expected_random(truth))
            scores["shortest_time"].append(_ndcg(truth, -duration))
            scores["fewest_transfers"].append(_ndcg(truth, -transfers - 1e-3 * duration))
            scores["shortest_walk"].append(_ndcg(truth, -walk))
        result[profile] = {name: round(float(np.mean(v)), 4) for name, v in scores.items()}
        result[profile]["xgbranker"] = round(
            metadata["metrics"][profile]["group_holdout"]["ndcg_at_3"], 4
        )
        result[profile]["validation_od_count"] = len(groups)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
