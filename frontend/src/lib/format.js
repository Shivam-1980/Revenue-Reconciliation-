

export const fmt = n => new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(Number(n || 0));

export const money = n => `${Number(n || 0) < 0 ? "-" : ""}₹${fmt(Math.abs(Number(n || 0)))}`;

export const signedMoney = n => `${Number(n || 0) < 0 ? "-" : ""}₹${fmt(Math.abs(Number(n || 0)))}`;

export const money0 = n => `₹${new Intl.NumberFormat("en-IN", {maximumFractionDigits:0}).format(Number(n || 0))}`;

export const money2 = n => `₹${new Intl.NumberFormat("en-IN", {maximumFractionDigits:2}).format(Number(n || 0))}`;
