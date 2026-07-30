namespace trustsphere.risk;

entity Transactions {
  key TRANSACTION_ID          : String(20);
      COMPANY_ID               : Integer;
      LEGAL_NAME                : String(150);
      AMOUNT_USD                : Decimal(15,2);
      TRANSACTION_TYPE         : String(20);
      PAYMENT_PURPOSE          : String(50);
      IS_CROSS_BORDER          : Boolean;
      INITIATED_AT              : DateTime;
      ORIGIN_COUNTRY_CODE       : String(3);
      ORIGIN_FATF_STATUS       : String(30);
      ORIGIN_SANCTIONS_LIST    : Boolean;
      ORIGIN_COUNTRY_RISK_TIER : String(10);
      DEST_COUNTRY_CODE        : String(3);
      DEST_FATF_STATUS         : String(30);
      DEST_SANCTIONS_LIST      : Boolean;
      DEST_COUNTRY_RISK_TIER   : String(10);
      KYC_STATUS                : String(20);
      KYC_RISK_RATING           : String(10);
      KYC_EXPIRY_DATE           : Date;
      PEP_ASSOCIATED            : Boolean;
      SANCTIONS_HIT             : Boolean;
      ADVERSE_MEDIA_FLAG        : Boolean;
      RELATIONSHIP_START_DATE   : Date;
      AVG_AMOUNT_USD            : Decimal(15,2);
      STDDEV_AMOUNT_USD         : Decimal(15,2);
      AVG_DAILY_COUNT           : Decimal(6,2);
      MAX_DAILY_COUNT           : Integer;
      NEW_COUNTERPARTY_PCT      : Decimal(6,2);
      total_score                : Decimal(5,1);
      tier                        : String(10);
      explanation                 : LargeString;

      // Human-decision / audit fields — written back by the app
      status       : String(20) default 'Open';   // Open | Escalated | Reviewed | Cleared
      analyst      : String(50);
      decidedAt    : DateTime;
      decisionNote : String(200);
}
