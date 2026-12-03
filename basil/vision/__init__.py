"""Vision: a cheap scene-change gate in front of Claude vision."""
from .analyzer import ANALYSIS_SCHEMA, VisionAnalyzer, parse_analysis
from .detector import SceneChangeDetector, change_score, fingerprint
from .pipeline import VisionPipeline, thumbnail_b64

__all__ = ["ANALYSIS_SCHEMA", "VisionAnalyzer", "parse_analysis", "SceneChangeDetector", "change_score",
           "fingerprint", "VisionPipeline", "thumbnail_b64"]
