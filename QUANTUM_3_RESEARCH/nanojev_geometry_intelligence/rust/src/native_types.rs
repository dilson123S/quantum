macro_rules! unit {
    ($t:ident,$v:ty) => {
        #[derive(Clone, Copy, Debug, PartialEq, PartialOrd)]
        pub struct $t(pub $v);
    };
}
unit!(PriceTicks, i64);
unit!(TimestampMillis, i64);
unit!(PriceDistance, i64);
unit!(MoneyUsd, f64);
unit!(RiskFraction, f64);
unit!(LotSize, f64);
unit!(ContractSize, f64);
unit!(NormalizedReturn, f64);
impl PriceTicks {
    pub fn shifted(self, d: PriceDistance) -> Option<Self> {
        self.0.checked_add(d.0).map(Self)
    }
}
impl MoneyUsd {
    pub fn budget(self, r: RiskFraction) -> Self {
        Self(self.0 * r.0)
    }
}
impl PriceDistance {
    pub fn usd(self, c: ContractSize, q: LotSize) -> MoneyUsd {
        MoneyUsd(self.0 as f64 * c.0 * 0.01 * q.0)
    }
}
