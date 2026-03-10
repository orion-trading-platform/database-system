# API Hot vs Slow Path Analysis

Comparison of the high-throughput 'Hot Path' (Bigtable) and the transactional 'Slow Path' (Cloud SQL).



### 1. Hot Path: Order Placement (High Throughput)
Direct Bigtable write optimized for speed. No ACID transaction.

![Hot Path](hot_path.png)

### 2. Slow Path: User Registration (Transactional)
Cloud SQL transaction with ACID guarantees and heavy computation.

![Slow Path](slow_path.png)
