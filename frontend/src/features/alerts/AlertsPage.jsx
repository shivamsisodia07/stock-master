import React, { useEffect, useState } from "react";
import WorkspaceLayout, { Breadcrumb } from "../../components/WorkspaceLayout.jsx";
import LoadingIndicator from "../../components/LoadingIndicator.jsx";
import { money, relativeTime } from "../../lib/format.js";
import useMarketData from "../scanner/useMarketData.js";
import useAlerts from "./useAlerts.js";
import useWatchlist from "../watchlist/useWatchlist.js";
import { deliverAlert } from "../../lib/api.js";

function alertRange(rule) {
  return `${money(Math.min(rule.distal, rule.proximal))}–${money(Math.max(rule.distal, rule.proximal))}`;
}

export default function AlertsPage({ navigate }) {
  const market = useMarketData();
  const watchlist = useWatchlist();
  const alerts = useAlerts(market.stocks, !market.loading && !market.error);
  const [notice, setNotice] = useState("");
  const [telegramEnabled, setTelegramEnabled] = useState(alerts.delivery.telegram_enabled);
  const [telegramChatId, setTelegramChatId] = useState(alerts.delivery.telegram_chat_id);
  const [telegramSettingsOpen, setTelegramSettingsOpen] = useState(false);
  const [editingChatId, setEditingChatId] = useState(!alerts.delivery.telegram_chat_id);
  const [selectedSymbol, setSelectedSymbol] = useState("");
  const [direction, setDirection] = useState("above");
  const [targetPrice, setTargetPrice] = useState("");
  const [alertNote, setAlertNote] = useState("");
  const connectedChat = alerts.delivery.telegram_verified_chat_id === telegramChatId.trim()
    ? alerts.delivery.telegram_chat_name
    : "";

  useEffect(() => {
    setTelegramEnabled(alerts.delivery.telegram_enabled);
    setTelegramChatId(alerts.delivery.telegram_chat_id);
    setEditingChatId(!alerts.delivery.telegram_chat_id);
  }, [alerts.delivery.telegram_enabled, alerts.delivery.telegram_chat_id]);

  function addPriceAlert(event) {
    event.preventDefault();
    if (!alerts.telegramReady) {
      setNotice("Click Telegram notification settings above to enable notifications before creating alerts.");
      return;
    }
    const stock = market.stocks.find((item) => item.symbol === selectedSymbol);
    if (!stock) {
      setNotice("Select a stock from the available market data.");
      return;
    }
    alerts.addPriceRule({
      symbol: stock.symbol,
      name: stock.name,
      direction,
      targetPrice: Number(targetPrice),
      note: alertNote.trim(),
    });
    setTargetPrice("");
    setAlertNote("");
    setNotice(`Price alert saved for ${stock.symbol}.`);
  }

  async function saveDelivery() {
    const chatId = telegramChatId.trim();
    if (telegramEnabled && !chatId) {
      setTelegramSettingsOpen(true);
      setEditingChatId(true);
      setNotice("Enter a Telegram chat ID before enabling notifications.");
      return;
    }
    const verificationMatches = alerts.delivery.telegram_verified_chat_id === chatId;
    const delivery = {
      telegram_enabled: telegramEnabled,
      telegram_chat_id: chatId,
      telegram_chat_name: verificationMatches ? alerts.delivery.telegram_chat_name : "",
      telegram_verified_chat_id: verificationMatches ? chatId : "",
      telegram_verified_at: verificationMatches ? alerts.delivery.telegram_verified_at : "",
    };
    alerts.saveDelivery(delivery);
    setEditingChatId(!chatId);
    setNotice("Telegram alert settings saved.");
  }

  async function testDelivery() {
    try {
      const chatId = telegramChatId.trim();
      const result = await deliverAlert({
        telegram_enabled: telegramEnabled,
        telegram_chat_id: chatId,
        title: "swingTrader test alert",
        message: "This is a test alert from swingTrader.",
      });
      alerts.saveDelivery({
        ...alerts.delivery,
        telegram_enabled: telegramEnabled,
        telegram_chat_id: chatId,
        telegram_chat_name: result.chat_name || "Telegram chat",
        telegram_verified_chat_id: chatId,
        telegram_verified_at: new Date().toISOString(),
      });
      setEditingChatId(false);
      setNotice("Test alert delivered successfully.");
    } catch (error) {
      setNotice(error.message || "Unable to deliver the test alert.");
    }
  }

  async function enableNotifications() {
    const result = await alerts.enableNotifications();
    setNotice(result === "granted"
      ? "Browser notifications are enabled."
      : result === "unsupported"
        ? "This browser does not support notifications."
        : "Notification permission was not granted.");
  }

  return (
    <WorkspaceLayout view="alerts" navigate={navigate} watchlistCount={watchlist.symbols.length} alertCount={alerts.rules.length} stocks={market.stocks}>
      <header className="topbar">
        <Breadcrumb navigate={navigate} current="Alerts" />
        <div className="top-actions">
          <div className="market-status"><i style={{ background: market.error ? "var(--red)" : "var(--green)" }} /><span>{market.error ? "FEED UNAVAILABLE" : "ALERT MONITOR"}</span></div>
          <div className="date-label">{market.updatedAt ? relativeTime(market.updatedAt) : market.loading ? <LoadingIndicator compact label="Waiting for quotes" /> : "No quotes yet"}</div>
        </div>
      </header>

      <section className="page-heading alerts-page-heading flex flex-col items-start gap-3 min-[561px]:flex-row min-[561px]:items-end min-[561px]:justify-between">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" />PORTFOLIO MONITORING</div>
          <h1>Price alerts, <span>in one place.</span></h1>
          <p className="page-subtitle">Manage price targets, zone-entry rules, and recent triggers.</p>
        </div>
        {/* <button className="primary-button" onClick={enableNotifications}>Enable notifications</button> */}
      </section>

      <section className="alerts-overview grid grid-cols-2 gap-2 min-[561px]:grid-cols-3 min-[561px]:gap-3" aria-label="Alert summary">
        <article className="alerts-stat"><span>ACTIVE RULES</span><strong>{alerts.rules.length}</strong><small>Saved zone-entry alerts</small></article>
        <article className="alerts-stat"><span>RECENT TRIGGERS</span><strong>{alerts.history.length}</strong><small>Latest events on this device</small></article>
        <article className="alerts-stat"><span>QUOTE MONITOR</span><strong className={market.error ? "status-unavailable" : ""}>{market.error ? "Offline" : "Active"}</strong><small>{market.error ? "Check the market-data API" : "Checks refreshed market prices"}</small></article>
      </section>

      {market.error && <div className="error-banner" role="alert">{market.error}</div>}
      {notice && <p className="notification-note alerts-notice" role="status">{notice}</p>}

      <section className="alerts-delivery-panel" aria-labelledby="alert-delivery-title">
        <div className="alerts-section-heading">
          <div><h2 id="alert-delivery-title">Telegram delivery</h2><p>Send triggered price and zone alerts to your Telegram chat. The bot token is loaded from the server environment.</p></div>
        </div>
        <div className="telegram-settings-summary">
          <button
            className={`secondary-button ${telegramSettingsOpen ? "is-open" : ""}`}
            type="button"
            aria-expanded={telegramSettingsOpen}
            aria-controls="telegram-settings-content"
            onClick={() => setTelegramSettingsOpen((open) => !open)}
          >Telegram settings</button>
          {/* {connectedChat
            ? <span className={`telegram-summary-status ${alerts.delivery.telegram_enabled ? "is-connected" : ""}`}>Connected to {connectedChat}{alerts.delivery.telegram_enabled ? "" : " · notifications off"}</span>
            : alerts.delivery.telegram_chat_id
              ? <span className="telegram-summary-status">Telegram chat is not verified</span>
              : <span className="telegram-summary-status">Not configured</span>} */}
        </div>
        {telegramSettingsOpen && <div className="telegram-settings-content" id="telegram-settings-content">
          <label className="telegram-enable-setting">
            <input type="checkbox" checked={telegramEnabled} onChange={(event) => setTelegramEnabled(event.target.checked)} />
            <span><strong>Enable Telegram notifications</strong><small>Required before you can create price or zone alerts.</small></span>
          </label>
          {editingChatId || !alerts.delivery.telegram_chat_id
            ? <label className="telegram-chat-field">
              Telegram chat or group ID
              <input aria-label="Telegram chat or group ID" value={telegramChatId} onChange={(event) => setTelegramChatId(event.target.value)} placeholder="-1001234567890" />
            </label>
            : <div className="telegram-saved-chat">
              <div>
                <span>Saved destination</span>
                {connectedChat
                  ? <strong>{connectedChat}</strong>
                  : <strong>{alerts.delivery.telegram_chat_id}</strong>}
                <small>Chat ID: {alerts.delivery.telegram_chat_id}</small>
              </div>
              <button className="text-button" type="button" onClick={() => setEditingChatId(true)}>Change chat ID</button>
            </div>}
          {connectedChat
            ? <p className="telegram-connection-status is-connected" role="status"><strong>Connected to {connectedChat}</strong><span>Chat ID: {telegramChatId.trim()}{alerts.delivery.telegram_verified_at ? ` · verified ${relativeTime(alerts.delivery.telegram_verified_at)}` : ""}</span></p>
            : telegramChatId.trim()
              ? <p className="telegram-connection-status" role="status">Chat ID saved, but not verified. Send a test alert to confirm the connection.</p>
              : <p className="telegram-connection-status">Enter a chat ID, then save or send a test alert. The chat name is filled in after Telegram confirms delivery.</p>}
          <div className="alerts-delivery-actions">
            <button className="secondary-button" type="button" onClick={saveDelivery}>Save settings</button>
            <button className="primary-button" type="button" onClick={testDelivery} disabled={!telegramEnabled || !telegramChatId.trim()}>Send test alert</button>
          </div>
        </div>}
      </section>

      {/* <section className="alerts-delivery-panel" aria-labelledby="price-alert-title">
        <div className="alerts-section-heading">
          <div><h2 id="price-alert-title">Set a stock price alert</h2><p>Get notified when a refreshed quote crosses your target. Add a note to include context in the alert.</p></div>
        </div>
        <form className="price-alert-form" onSubmit={addPriceAlert}>
          <label className="filter-control">
            Stock
            <select value={selectedSymbol} onChange={(event) => setSelectedSymbol(event.target.value)} required>
              <option value="">Select a stock</option>
              {market.stocks.map((stock) => <option key={stock.symbol} value={stock.symbol}>{stock.symbol} · {stock.name}</option>)}
            </select>
          </label>
          <label className="filter-control">
            Alert when price moves
            <select value={direction} onChange={(event) => setDirection(event.target.value)}>
              <option value="above">Above or equal to</option>
              <option value="below">Below or equal to</option>
            </select>
          </label>
          <label className="filter-control">
            Target price
            <input type="number" min="0.01" step="any" value={targetPrice} onChange={(event) => setTargetPrice(event.target.value)} required />
          </label>
          <label className="filter-control price-alert-note">
            Saved note (optional)
            <textarea maxLength={500} rows={2} value={alertNote} onChange={(event) => setAlertNote(event.target.value)} placeholder="Why this price matters..." />
          </label>
          <button className="primary-button" type="submit" disabled={!market.stocks.length || !alerts.telegramReady}>Save price alert</button>
        </form>
        {!alerts.telegramReady && <p className="telegram-alert-requirement">Enable Telegram notifications and set a chat ID in Telegram notification settings before creating alerts.</p>}
      </section> */}

      <section className="alerts-panel">
        <div className="alerts-section-heading">
          <div><h2>Active rules</h2><p>Rules notify you when a refreshed quote crosses a price target or enters its saved zone.</p></div>
          <span className="alerts-total">{alerts.rules.length} total</span>
        </div>
        {!alerts.rules.length
          ? <div className="empty-alerts">No active rules yet. Set a price alert above or add a zone alert from the scanner.</div>
          : <div className="alert-list">{alerts.rules.map((rule) => (
            <div className="alert-list-row" key={rule.id}>
              <span className={`alert-dot ${rule.type}`} />
              <div><strong>{rule.name} ({rule.symbol})</strong><small>{rule.kind === "price"
                ? `Price ${rule.direction} ${money(rule.target_price)}${rule.note ? ` · Note: ${rule.note}` : ""}`
                : `${rule.timeframe} ${rule.type} zone · ${alertRange(rule)}`}</small></div>
              <button className="text-button" onClick={() => alerts.removeRule(rule.id)}>Remove</button>
            </div>
          ))}</div>}

        <div className="alerts-section-heading alerts-trigger-heading">
          <div><h2>Recent triggers</h2><p>Price movements that entered an alert zone.</p></div>
          {alerts.history.length > 0 && <button className="text-button" onClick={alerts.clearHistory}>Clear history</button>}
        </div>
        {!alerts.history.length
          ? <div className="empty-alerts">Triggered alerts will appear here.</div>
          : <div className="alert-list">{alerts.history.map((item, index) => (
            <div className="alert-list-row" key={`${item.id}-${item.triggered_at}-${index}`}>
              <span className={`alert-dot ${item.type}`} />
              <div><strong>{item.kind === "price"
                ? `${item.name} crossed ${item.direction} ${money(item.target_price)}`
                : `${item.name} entered a ${item.type} zone`}</strong><small>{money(item.price)} · {new Date(item.triggered_at).toLocaleString()}{item.note ? ` · Note: ${item.note}` : ""}</small></div>
            </div>
          ))}</div>}
      </section>
    </WorkspaceLayout>
  );
}
