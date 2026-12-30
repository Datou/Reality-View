# Upstream provenance

The autonomous-driving work in this repository is a secondary development based on the JevPilot project by Standard Agents.

- Upstream project: <https://github.com/standardagents/jevpilot>
- Audited upstream reference used during development: commit `e1beeb13b9a928fb76f167f86af584f4ce9cf180`
- Local project changes: BEV/LiDAR preprocessing, camera–LiDAR front fusion, traffic-light classification, evaluation gates, model serving, and policy-network training/export.

The RV experiments and capture clients are included. The simulator source and external decision service remain separate. The parking demo uses [Datou/brilliant-simulator](https://github.com/Datou/brilliant-simulator/tree/edea1400b13d9cf8c1998714286ae8725a91d27c).
