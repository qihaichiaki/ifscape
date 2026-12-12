-- Values are in design pixels and fixed ticks (60 ticks = 1 second).
-- Shorten the duration, then replay RIGHT to compare the same first delivery.
return {
    boostTicks = 75,
    speedFactor = 2,
    rechargeTicks = 150,
    windRadius = 48,
    mailRadius = 56,
    winds = {"wind1", "wind2", "wind3"},
    stops = {"cape", "orchard", "mill"}
}
