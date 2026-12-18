# Galaxy Scripting – AI & Tech Tree

## Task routing refinement

Separate AI policy from deterministic spawning: target choice, retreat, counters, production and research decisions belong here; fixed timer spawns belong to `galaxy-game-systems`. Bound sensing by region/range and separate scoring from orders. Avoid reissuing an unchanged order each tick. Confirm native AI signatures and initialization from the target libraries before using them.
