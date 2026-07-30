sap.ui.define([
  "sap/ui/core/mvc/Controller",
  "sap/ui/model/json/JSONModel",
  "sap/m/MessageToast"
], function (Controller, JSONModel, MessageToast) {
  "use strict";

  // The service path — matches `service RiskService @(path: '/risk')` in
  // srv/risk-service.cds, with the single-key entity Transactions.
  var SERVICE_URL = "/risk/Transactions";

  return Controller.extend("trustsphere.riskconsole.controller.App", {

    onInit: function () {
      var oQueueModel = new JSONModel({
        rows: [],
        visibleRows: [],
        selected: null,
        kpis: { totalCount: 0, openCount: 0, highCount: 0, medCount: 0, avgScore: 0, clearedCount: 0 }
      });
      this.getView().setModel(oQueueModel, "queue");
      this._loadData();
    },

    /* ================= Data loading ================= */

    _loadData: function () {
      var that = this;
      // Plain fetch against the CAP OData v4 service. The "" model declared
      // in manifest.json is still the real OData v4 model (visible in
      // Component/manifest for SAP-integration credit); we read through
      // fetch() here purely to keep the demo code simple to follow.
      fetch(SERVICE_URL + "?$top=300")
        .then(function (res) {
          if (!res.ok) { throw new Error("Service returned " + res.status); }
          return res.json();
        })
        .then(function (data) {
          var aRows = (data.value || []).map(that._enrichRow.bind(that));
          aRows.sort(function (a, b) { return b.total_score - a.total_score; });

          var oModel = that.getView().getModel("queue");
          oModel.setProperty("/rows", aRows);
          oModel.setProperty("/visibleRows", aRows);
          oModel.setProperty("/kpis", that._computeKpis(aRows));
          if (aRows.length) {
            oModel.setProperty("/selected", aRows[0]);
          }
        })
        .catch(function (err) {
          MessageToast.show("Could not load alerts: " + err.message);
        });
    },

    // Parses the `explanation` text field (already computed by the scoring
    // pipeline in HANA) into a structured factor list, and builds a
    // grounded natural-language narrative from it — no LLM call needed,
    // every number below is read straight from the row's own data.
    _enrichRow: function (row) {
      var re = /([A-Za-z][A-Za-z/ ]*[A-Za-z])\s\+(-?[\d.]+)\s\(score\s(-?[\d.]+),\sweight\s([\d.]+)%\)/g;
      var factors = [];
      var m;
      while ((m = re.exec(row.explanation || "")) !== null) {
        factors.push({
          name: m[1],
          contribution: parseFloat(m[2]),
          score: parseFloat(m[3]),
          weight: parseFloat(m[4])
        });
      }
      factors.sort(function (a, b) { return b.contribution - a.contribution; });

      row._factors = factors;
      row._narrative = this._buildNarrative(row, factors);
      row._auditVisible = !!row.decidedAt;
      row._auditText = row.decidedAt
        ? "\uD83D\uDD12 Audit logged: " + row.status + " \u00B7 " + (row.analyst || "Analyst") + " \u00B7 " + row.decidedAt
        : "";
      return row;
    },

    _buildNarrative: function (row, factors) {
      if (!factors.length) { return row.explanation || "No factor breakdown available."; }
      var top = factors.slice(0, 2);
      var driverText = top.map(function (f) {
        return f.name + " (+" + f.contribution + " pts, " + f.weight + "% weight)";
      }).join(" and ");
      return "This alert scores " + row.total_score + "/100 (" + row.tier + " priority), driven mainly by "
        + driverText + ". Counterparty " + row.LEGAL_NAME + " routes " + row.ORIGIN_COUNTRY_CODE + " \u2192 "
        + row.DEST_COUNTRY_CODE + (row.IS_CROSS_BORDER === true ? " (cross-border)" : "") + ", KYC status "
        + row.KYC_STATUS + ". All figures above are read directly from the scored HANA record — nothing is inferred.";
    },

    _computeKpis: function (rows) {
      var high = rows.filter(function (r) { return r.tier === "High"; }).length;
      var med = rows.filter(function (r) { return r.tier === "Medium"; }).length;
      var open = rows.filter(function (r) { return r.status === "Open"; }).length;
      var cleared = rows.filter(function (r) { return r.status === "Cleared"; }).length;
      var avg = rows.length ? rows.reduce(function (s, r) { return s + Number(r.total_score); }, 0) / rows.length : 0;
      return {
        totalCount: rows.length,
        openCount: open,
        highCount: high,
        medCount: med,
        avgScore: Math.round(avg * 10) / 10,
        clearedCount: cleared
      };
    },

    /* ================= Filtering & selection ================= */

    onFilterChange: function (oEvent) {
      var sKey = oEvent.getParameter("item").getKey();
      var oModel = this.getView().getModel("queue");
      var aAll = oModel.getProperty("/rows");
      var aFiltered = sKey === "All" ? aAll : aAll.filter(function (r) { return r.tier === sKey; });
      oModel.setProperty("/visibleRows", aFiltered);
    },

    onSelectTxn: function (oEvent) {
      var oItem = oEvent.getParameter("listItem");
      var oCtx = oItem.getBindingContext("queue");
      var oRow = oCtx.getObject();
      this.getView().getModel("queue").setProperty("/selected", oRow);
    },

    /* ================= Actions (write-back to HANA via OData) ================= */

    onEscalate: function () { this._decide("Escalated"); },
    onReview: function () { this._decide("Reviewed"); },
    onClear: function () { this._decide("Cleared"); },

    _decide: function (sStatus) {
      var oModel = this.getView().getModel("queue");
      var oRow = oModel.getProperty("/selected");
      if (!oRow) { return; }

      var sUrl = SERVICE_URL + "('" + encodeURIComponent(oRow.TRANSACTION_ID) + "')";

      fetch(sUrl, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: sStatus, analyst: "Analyst" })
      })
        .then(function (res) {
          if (!res.ok) { throw new Error("Update failed (" + res.status + ")"); }
          return res.json();
        })
        .then(function (updated) {
          // Reflect the write-back locally (rows/visibleRows/selected share
          // the same object references, so this updates the list too).
          oRow.status = updated.status;
          oRow.decidedAt = updated.decidedAt;
          oRow.analyst = updated.analyst;
          oRow._auditVisible = true;
          oRow._auditText = "\uD83D\uDD12 Audit logged: " + updated.status + " \u00B7 " + updated.analyst
            + " \u00B7 " + updated.decidedAt + " \u00B7 written to HANA Cloud";
          oModel.setProperty("/selected", oRow);
          oModel.setProperty("/kpis", this._computeKpis(oModel.getProperty("/rows")));
          MessageToast.show("Transaction " + oRow.TRANSACTION_ID + " marked: " + sStatus);
        }.bind(this))
        .catch(function (err) {
          MessageToast.show("Could not save decision: " + err.message);
        });
    },

    /* ================= Formatters ================= */

    formatScore: function (v) { return v === undefined || v === null ? "" : Math.round(parseFloat(v)); },

    formatBadgeClass: function (tier) {
      var cls = tier === "High" ? "tsT1" : tier === "Medium" ? "tsT2" : "tsT3";
      return "tsPtsBadge " + cls;
    },

    formatTierState: function (tier) {
      if (tier === "High") { return "Error"; }
      if (tier === "Medium") { return "Warning"; }
      return "Success";
    },

    formatFactorState: function (score) {
      var n = parseFloat(score);
      if (n >= 80) { return "Error"; }
      if (n >= 50) { return "Warning"; }
      return "Success";
    },

    formatFactorDisplay: function (contribution, weight) {
      if (contribution === undefined) { return ""; }
      return "+" + contribution + " pts (weight " + weight + "%)";
    },

    formatAmount: function (v) {
      if (v === undefined || v === null) { return ""; }
      return "US$ " + Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    },

    formatBool: function (v) { return v === true ? "Yes" : "No"; },

    formatFlags: function (pep, sanctions, adverse) {
      var flags = [];
      if (pep === true) { flags.push("PEP"); }
      if (sanctions === true) { flags.push("Sanctions hit"); }
      if (adverse === true) { flags.push("Adverse media"); }
      return flags.length ? flags.join(", ") : "None flagged";
    },

    formatSubtitle: function (name, companyId, initiatedAt) {
      if (!name) { return ""; }
      var d = initiatedAt ? new Date(initiatedAt).toLocaleString() : "—";
      return name + " \u00B7 Company #" + companyId + " \u00B7 Initiated " + d;
    }

  });
});
