"""How the model works — plain-language explanation with validation figures."""
from pathlib import Path

import streamlit as st

from data_access import FIGURES_DIR, LOGO_PATH

st.set_page_config(page_title="Methodology", page_icon=str(LOGO_PATH), layout="wide")
st.title("Methodology")

st.markdown(
    """
### 1. Demand is summarized into demand nodes

The dataset has roughly 10,000 incidents on record that have full data at distinct addresses — too many
to feed directly into a location optimizer. The model clusters them via k-means
into about 250 representative **demand nodes**. Each node carries the cluster's
center coordinates, the incident count it represents (its "weight"), the
majority call type (EMS / Fire / Other), and the majority district label.
The optimizer then evaluates each candidate station against these 250 nodes
instead of the 10,000 raw points — which is what makes the math tractable
while preserving where demand actually concentrates.

### 2. Candidate station sites come from a 1-km grid

The optimizer can only place stations at locations it knows about. The
candidate set is built two ways: the six existing stations are always
included, and a 1-kilometer grid of additional sites is laid over the service area's
official town boundary. Each grid point is snapped to the nearest
road-network node so candidates sit on a real road, and any grid point
within ~100 m of an existing station is dropped to avoid duplicates. The
optimizer chooses *k* sites from this combined pool.

### 3. Travel times come from OpenStreetMap

Every road segment in and around the service area has a posted speed and a length. The
model uses OpenStreetMap data (via `osmnx`) to compute the minimum drive time
from every candidate site (§2) to every demand node (§1).

### 4. An "experience modifier" calibrates the OSM times

Raw OSM drive times assume free-flow speed on every road. Real responses run
slower because of traffic, weather, signals, and the cold start of a stationary
truck. The model fits a multiplier — segmented by season, day type, and time
of day — that maps OSM time onto observed dispatch-to-arrival data. Town-centre
zones get an additional small premium on top.

The chart below shows how well the calibrated drive times match observed
incidents — after fitting, the modeled times cluster tightly around the
historical reality.
"""
)

col_pre, col_post = st.columns(2)
pre = FIGURES_DIR / "drive_time_kde_pre.png"
post = FIGURES_DIR / "drive_time_kde_post.png"
with col_pre:
    if pre.exists():
        st.image(str(pre),
                 caption="Before calibration: raw OSM time vs observed.",
                 use_container_width=True)
with col_post:
    if post.exists():
        st.image(str(post),
                 caption="After calibration: adjusted modeled time vs observed.",
                 use_container_width=True)

st.markdown(
    """
### 5. The optimizer picks station locations

Given the demand nodes (§1) and candidate sites (§2), the optimizer chooses
*k* candidates that best meet the chosen objective subject to the chosen
constraint.

**The constraint** — *Locked Primary Station* vs *Unconstrained:*

The Locked variant forces the primary station to be one of the *k* picks,
regardless of what an unconstrained search would prefer. It reflects the
practical reality that Central might need to be kept. The Unconstrained variant has
no required candidates; the optimizer is free to pick any *k* from the pool.
Mechanically the difference is one LP equality constraint. The unconstrained
runs are useful as a "if we were starting from scratch" baseline against the
locked recommendation.

**The objective** — *Coverage* vs *Balanced Response Time:*

- **Coverage** maximizes the incident-weighted fraction of demand nodes
  reachable within the short (6 min total response time) and long (8 min total)
  thresholds. It's the right objective when the question is "how many people
  get a fast response?" — districts with more incidents pull harder on the
  answer.
- **Balanced Response Time** minimizes the standard deviation of per-node
  response times — every demand node counts equally regardless of how many
  incidents it represents. It's the right objective when the question is
  "does *every* district get a fair response, including the rural ones?"
  The mean is used as a tiebreaker among equally-balanced layouts.

The two objectives agree on some stations but diverge as the number of stations grow.  
Coverage tends to favor placing additional stations near demand
concentrations, while Balanced will sacrifice some average for a rural
district that would otherwise wait too long.

### 6. k is chosen by marginal gain

Adding stations always helps but the payoff diminishes. The chart below shows
how short-window and long-window coverage rise with k.
"""
)

ksweep = FIGURES_DIR / "k_sweep.png"
if ksweep.exists():
    st.image(str(ksweep), caption="Coverage and response time vs number of stations.",
             use_container_width=True)

st.markdown(
    """
### 7. Reuse vs. new sites

When the optimizer's chosen location falls within 1 km of an existing station,
the report labels it as a reuse of that station rather than a new site — based
on the same proximity threshold (`existing_station_proximity_min`) the rest of
the project uses.
"""
)
