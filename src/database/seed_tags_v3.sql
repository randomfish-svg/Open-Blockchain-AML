INSERT INTO tags (name, default_risk_score) VALUES
    ('high_risk', 75),
    ('no_kyc', 65),
    ('scam', 95),
    ('stolen_funds', 100),
    ('ofac_sdn', 100),
    ('uk_asset_freeze', 100),
    ('eu_transaction_ban', 100),
    ('un_sanctioned', 100),
    ('ch_transaction_ban', 100),
    ('ca_asset_freeze', 100),
    ('exchange_unlicensed', 75)
ON CONFLICT(name) DO UPDATE SET default_risk_score = excluded.default_risk_score;
