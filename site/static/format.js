// Shared display of figures from filings. Callers escape text or assign it with textContent.
window.CollegeFormat = (() => {
  function money(value) {
    if (value >= 1e7) return `₹${(value / 1e7).toFixed(2).replace(/\.?0+$/, "")} crore`;
    if (value >= 1e5) return `₹${(value / 1e5).toFixed(2).replace(/\.?0+$/, "")} lakh`;
    return `₹${Math.round(value).toLocaleString("en-IN")}`;
  }

  function show(kind, value) {
    if (value === null || value === undefined) return "–";
    if (kind === "text") return String(value);
    if (kind === "money") return money(value);
    if (kind === "pct") return `${value.toFixed(value >= 10 || value === 0 ? 0 : 1)}%`;
    if (kind === "ratio") return value.toFixed(1);
    if (kind === "dec" || kind === "grade") return value.toFixed(2);
    return Math.round(value).toLocaleString("en-IN");
  }

  return { money, show };
})();
