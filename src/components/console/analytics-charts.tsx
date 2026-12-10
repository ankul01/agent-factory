"use client";

import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

export function ChartPanel({
  title,
  data,
  color,
}: {
  title: string;
  data: Array<{ name: string; count: number }>;
  color: string;
}) {
  return (
    <section className="af-chart-section">
      <h2>{title}</h2>
      {data.length === 0 ? (
        <p>No data recorded.</p>
      ) : (
        <div className="af-chart">
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={data}>
              <CartesianGrid stroke="var(--border)" vertical={false} />
              <XAxis dataKey="name" tick={{ fill: "var(--muted-foreground)", fontSize: 11 }} />
              <YAxis allowDecimals={false} tick={{ fill: "var(--muted-foreground)", fontSize: 11 }} />
              <Tooltip
                cursor={{ fill: "var(--muted)", opacity: 0.4 }}
                contentStyle={{
                  background: "var(--popover)",
                  border: "1px solid var(--border)",
                  borderRadius: "6px",
                  color: "var(--foreground)",
                }}
              />
              <Bar dataKey="count" fill={color} radius={2} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </section>
  );
}
