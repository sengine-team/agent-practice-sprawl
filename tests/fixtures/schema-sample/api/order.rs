use serde::{Deserialize, Serialize};

/// An order.
#[derive(Debug, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Order {
    pub order_id: u32,
    #[serde(rename = "qty")]
    quantity: u32,
}

#[derive(Debug)]
struct Plain {
    a: u8,
}

#[derive(Serialize)]
enum Status {
    Open,
    Closed(u8),
}
