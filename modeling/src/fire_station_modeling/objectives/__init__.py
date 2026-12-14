from .coverage import long_coverage, short_coverage, ems_coverage, fire_coverage, other_coverage
from .response_time import avg_response_time
from .cost import cost

REGISTRY = {
    "long_coverage":     long_coverage,
    "short_coverage":    short_coverage,
    "ems_coverage":      ems_coverage,
    "fire_coverage":     fire_coverage,
    "other_coverage":    other_coverage,
    "avg_response_time": avg_response_time,
    "cost":              cost,
}
