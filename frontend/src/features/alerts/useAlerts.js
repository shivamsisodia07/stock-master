import { useCallback, useEffect, useRef } from "react";
import { usePersistentArray } from "../../lib/storage.js";
import { deliverAlert } from "../../lib/api.js";

function isInsideZone(price, zone) {
  if (!zone) return false;
  return price >= Math.min(zone.proximal, zone.distal) && price <= Math.max(zone.proximal, zone.distal);
}

function crossedPriceTarget(previousPrice, price, rule) {
  const target = Number(rule.target_price);
  if (!Number.isFinite(target) || previousPrice === undefined) return false;
  if (rule.direction === "above") return previousPrice < target && price >= target;
  if (rule.direction === "below") return previousPrice > target && price <= target;
  return false;
}

function alertId(stock, zone) {
  return `${stock.symbol}:${zone.timeframe}:${zone.type}:${zone.formed_at}`;
}

export default function useAlerts(stocks, enabled = true) {
  const [rules, setRules] = usePersistentArray("pivot-zone-alerts");
  const [history, setHistory] = usePersistentArray("pivot-alert-history");
  const [deliveryRows, setDeliveryRows] = usePersistentArray("pivot-alert-delivery");
  const savedDelivery = deliveryRows[0] || {};
  const delivery = {
    telegram_enabled: false,
    telegram_chat_id: "",
    telegram_chat_name: "",
    telegram_verified_chat_id: "",
    telegram_verified_at: "",
    ...savedDelivery,
    telegram_enabled: savedDelivery.telegram_enabled === true,
    telegram_chat_id: typeof savedDelivery.telegram_chat_id === "string" ? savedDelivery.telegram_chat_id : "",
  };
  const telegramReady = Boolean(delivery.telegram_enabled && delivery.telegram_chat_id.trim());
  const previousPrices = useRef(new Map());

  const toggleRule = useCallback((stock, zone) => {
    const id = alertId(stock, zone);
    const alreadyActive = rules.some((rule) => rule.id === id);
    if (!alreadyActive && !telegramReady) return false;
    setRules((current) => current.some((rule) => rule.id === id)
      ? current.filter((rule) => rule.id !== id)
      : [...current, {
        id,
        symbol: stock.symbol,
        name: stock.name,
        timeframe: zone.timeframe,
        type: zone.type,
        proximal: zone.proximal,
        distal: zone.distal,
        formed_at: zone.formed_at,
        created_at: new Date().toISOString(),
      }]);
    return true;
  }, [rules, setRules, telegramReady]);

  const addPriceRule = useCallback(({ symbol, name, direction, targetPrice, note }) => {
    if (!telegramReady) return false;
    const id = `price:${Date.now()}:${Math.random().toString(36).slice(2, 8)}`;
    setRules((current) => [...current, {
      id,
      kind: "price",
      symbol,
      name,
      type: "price",
      direction,
      target_price: targetPrice,
      note,
      created_at: new Date().toISOString(),
    }]);
    return true;
  }, [setRules, telegramReady]);

  const removeRule = useCallback((id) => {
    setRules((current) => current.filter((rule) => rule.id !== id));
  }, [setRules]);

  const clearHistory = useCallback(() => setHistory([]), [setHistory]);

  const enableNotifications = useCallback(async () => {
    if (!("Notification" in window)) return "unsupported";
    return Notification.requestPermission();
  }, []);

  useEffect(() => {
    if (!enabled) {
      previousPrices.current.clear();
      return;
    }
    if (!stocks.length) return;
    const stockBySymbol = new Map(stocks.map((stock) => [stock.symbol, stock]));
    const newEvents = [];
    for (const rule of rules) {
      const stock = stockBySymbol.get(rule.symbol);
      if (!stock) continue;
      const price = stock.price;
      const previous = previousPrices.current.get(rule.symbol);
      const triggered = rule.kind === "price"
        ? crossedPriceTarget(previous, price, rule)
        : previous !== undefined && !isInsideZone(previous, rule) && isInsideZone(price, rule);
      if (triggered) {
        const event = {
          ...rule,
          price,
          triggered_at: new Date().toISOString(),
        };
        newEvents.push(event);
        if ("Notification" in window && Notification.permission === "granted") {
          const title = rule.kind === "price"
            ? `${stock.symbol} price alert`
            : `${stock.symbol} entered ${rule.type} zone`;
          const body = rule.kind === "price"
            ? `Price ${price.toFixed(2)} crossed ${rule.direction} ${Number(rule.target_price).toFixed(2)}.${rule.note ? ` Note: ${rule.note}` : ""}`
            : `Price ${price.toFixed(2)} · Zone ${Math.min(rule.distal, rule.proximal).toFixed(2)}–${Math.max(rule.distal, rule.proximal).toFixed(2)}`;
          new Notification(title, { body });
        }
        if (delivery.telegram_enabled && delivery.telegram_chat_id.trim()) {
          const title = rule.kind === "price"
            ? `${stock.symbol} price alert`
            : `${stock.symbol} zone alert`;
          const message = rule.kind === "price"
            ? `${stock.symbol} crossed ${rule.direction} ${Number(rule.target_price).toFixed(2)} at ${price.toFixed(2)}.${rule.note ? `\nNote: ${rule.note}` : ""}`
            : `${stock.symbol} entered ${rule.type} zone at ${price.toFixed(2)}. Zone: ${Math.min(rule.distal, rule.proximal).toFixed(2)}-${Math.max(rule.distal, rule.proximal).toFixed(2)}.`;
          deliverAlert({
            ...delivery,
            title,
            message,
          }).catch((error) => console.warn("Unable to deliver external alert.", error));
        }
      }
    }
    for (const stock of stocks) previousPrices.current.set(stock.symbol, stock.price);
    if (newEvents.length) setHistory((current) => [...newEvents, ...current].slice(0, 100));
  }, [stocks, rules, setHistory, enabled, delivery.telegram_enabled, delivery.telegram_chat_id]);

  return {
    rules,
    history,
    toggleRule,
    addPriceRule,
    removeRule,
    clearHistory,
    enableNotifications,
    delivery,
    telegramReady,
    saveDelivery: (value) => setDeliveryRows([value]),
    hasRule: (stock, zone) => rules.some((rule) => rule.id === alertId(stock, zone)),
  };
}

