"use client";

import { CartesianGrid, Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

/** Shared chart chrome: recessive axes and grid, text in text inks, never in series colours. */
export const AXIS_TICK = { fontSize: 12, fill: "var(--muted-foreground)" };
export const TOOLTIP_STYLE = {
  background: "var(--card)",
  border: "1px solid var(--border)",
  borderRadius: 8,
  fontSize: 12,
  color: "var(--foreground)",
};
export const GRID_STROKE = "var(--border)";

export type TemperaturePoint = { t: string; temp: number };

const celsius = (v: unknown) => `${Number(v).toFixed(1)} °C`;

/**
 * Temperature readings as one line, with the allowed range shaded and its limits marked.
 * Used for batch history, excursion detail and location readings so all three read the same.
 */
export function TemperatureChart({ data, min, max }: { data: TemperaturePoint[]; min?: number | null; max?: number | null }) {
  const hasRange = min != null && max != null && Number.isFinite(min) && Number.isFinite(max);
  return (
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={data} margin={{ top: 8, left: 4, right: 16, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke={GRID_STROKE} vertical={false} />
        {hasRange && <ReferenceArea y1={min} y2={max} fill="var(--chart-1)" fillOpacity={0.07} ifOverflow="extendDomain" />}
        {hasRange && (
          <ReferenceLine
            y={max}
            stroke="var(--muted-foreground)"
            strokeDasharray="4 4"
            label={{ value: `Max ${max} °C`, position: "insideTopRight", fontSize: 11, fill: "var(--muted-foreground)" }}
          />
        )}
        {hasRange && (
          <ReferenceLine
            y={min}
            stroke="var(--muted-foreground)"
            strokeDasharray="4 4"
            label={{ value: `Min ${min} °C`, position: "insideBottomRight", fontSize: 11, fill: "var(--muted-foreground)" }}
          />
        )}
        <XAxis dataKey="t" tick={{ ...AXIS_TICK, fontSize: 11 }} minTickGap={48} tickLine={false} axisLine={{ stroke: GRID_STROKE }} />
        <YAxis
          tick={{ ...AXIS_TICK, fontSize: 11 }}
          tickFormatter={(v: number) => `${v} °C`}
          domain={["auto", "auto"]}
          width={56}
          tickLine={false}
          axisLine={false}
        />
        <Tooltip
          contentStyle={TOOLTIP_STYLE}
          labelStyle={{ color: "var(--muted-foreground)", marginBottom: 2 }}
          formatter={(v) => [celsius(v), "Temperature"]}
          cursor={{ stroke: "var(--muted-foreground)", strokeDasharray: "3 3" }}
        />
        <Line
          type="monotone"
          dataKey="temp"
          name="Temperature"
          stroke="var(--chart-1)"
          strokeWidth={2}
          dot={false}
          activeDot={{ r: 4, stroke: "var(--card)", strokeWidth: 2 }}
        />
      </LineChart>
    </ResponsiveContainer>
  );
}
