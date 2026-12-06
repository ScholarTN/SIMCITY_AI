import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Table2 } from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle, Button } from "@/components/ui";
import { DataTypeBadge, Legend } from "@/components/common";
import { AXIS, GRID } from "@/lib/palette";
import { fmtNumber } from "@/lib/utils";

export interface SeriesDef {
  key: string;
  label: string;
  color: string;
  dashed?: boolean;
}

type Row = Record<string, number | string | null | undefined>;

const tooltipStyle = {
  contentStyle: { background: "#151F30", border: "1px solid #24324A", borderRadius: 6, fontSize: 12, color: "#F8FAFC" },
  labelStyle: { color: "#94A3B8", marginBottom: 4 },
  itemStyle: { color: "#F8FAFC", padding: 0 },
  cursor: { stroke: "#94A3B8", strokeDasharray: "3 3" },
};

/** Line chart with crosshair tooltip, recessive grid, legend for ≥2 series and a table view toggle. */
export function TrendChart({
  title,
  description,
  data,
  series,
  xKey = "year",
  format = (v: number) => fmtNumber(v, 2),
  dataType = "simulated estimate",
  height = 220,
  yDomain,
  zeroLine = false,
}: {
  title: string;
  description?: string;
  data: Row[];
  series: SeriesDef[];
  xKey?: string;
  format?: (v: number) => string;
  dataType?: string;
  height?: number;
  yDomain?: [number | string, number | string];
  zeroLine?: boolean;
}) {
  const [table, setTable] = useState(false);
  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>{title}</CardTitle>
          {description && <CardDescription className="mt-0.5">{description}</CardDescription>}
        </div>
        <div className="flex items-center gap-2">
          <DataTypeBadge type={dataType} />
          <Button variant="ghost" size="icon" aria-label={`Toggle table view for ${title}`} onClick={() => setTable((t) => !t)}>
            <Table2 className="h-4 w-4" />
          </Button>
        </div>
      </CardHeader>
      <CardContent>
        {series.length > 1 && (
          <div className="mb-2">
            <Legend items={series.map((s) => ({ color: s.color, label: s.label, dashed: s.dashed }))} />
          </div>
        )}
        {table ? (
          <DataTable data={data} columns={[{ key: xKey, label: xKey }, ...series.map((s) => ({ key: s.key, label: s.label }))]} format={format} />
        ) : (
          <div style={{ height }}>
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={data} margin={{ top: 6, right: 12, bottom: 0, left: 4 }}>
                <CartesianGrid stroke={GRID} strokeDasharray="0" vertical={false} />
                <XAxis dataKey={xKey} stroke={AXIS} tickLine={false} axisLine={{ stroke: GRID }} type="number" domain={["dataMin", "dataMax"]} allowDecimals={false} />
                <YAxis stroke={AXIS} tickLine={false} axisLine={false} width={64} tickFormatter={(v) => format(Number(v))} domain={yDomain ?? ["auto", "auto"]} />
                {zeroLine && <ReferenceLine y={0} stroke="#64748b" />}
                <Tooltip {...tooltipStyle} formatter={(v: number, name: string) => [format(Number(v)), name]} />
                {series.map((s) => (
                  <Line
                    key={s.key}
                    dataKey={s.key}
                    name={s.label}
                    stroke={s.color}
                    strokeWidth={2}
                    strokeDasharray={s.dashed ? "5 4" : undefined}
                    dot={{ r: 3, strokeWidth: 0, fill: s.color }}
                    activeDot={{ r: 5, stroke: "#151F30", strokeWidth: 2 }}
                    connectNulls
                    isAnimationActive={false}
                  />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

/** Horizontal diverging bar chart for differences (positive / negative coloured by sign, zero line). */
export function DiffBars({ title, description, data, format = (v: number) => fmtNumber(v, 2) }: {
  title: string;
  description?: string;
  data: { label: string; value: number }[];
  format?: (v: number) => string;
}) {
  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>{title}</CardTitle>
          {description && <CardDescription className="mt-0.5">{description}</CardDescription>}
        </div>
        <DataTypeBadge type="simulated" />
      </CardHeader>
      <CardContent>
        <div style={{ height: Math.max(160, data.length * 26 + 30) }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} layout="vertical" margin={{ top: 0, right: 16, bottom: 0, left: 8 }} barCategoryGap={4}>
              <CartesianGrid stroke={GRID} horizontal={false} />
              <XAxis type="number" stroke={AXIS} tickLine={false} axisLine={false} tickFormatter={(v) => format(Number(v))} />
              <YAxis type="category" dataKey="label" stroke={AXIS} tickLine={false} axisLine={false} width={170} />
              <ReferenceLine x={0} stroke="#64748b" />
              <Tooltip {...tooltipStyle} cursor={{ fill: "rgba(148,163,184,0.08)" }} formatter={(v: number) => [format(Number(v)), "intervention − baseline"]} />
              <Bar dataKey="value" radius={[0, 4, 4, 0]} isAnimationActive={false}>
                {data.map((d) => (
                  <Cell key={d.label} fill={d.value >= 0 ? "#338ced" : "#eb6263"} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </CardContent>
    </Card>
  );
}

/** Stacked share bars (e.g. income distribution) — one bar per year, 2px surface gap between segments. */
export function ShareBars({ title, data, keys, colors }: { title: string; data: Row[]; keys: string[]; colors: string[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <DataTypeBadge type="simulated" />
      </CardHeader>
      <CardContent>
        <div className="mb-2">
          <Legend items={keys.map((k, i) => ({ label: k, color: colors[i] }))} />
        </div>
        <div style={{ height: 220 }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: 4 }}>
              <CartesianGrid stroke={GRID} vertical={false} />
              <XAxis dataKey="year" stroke={AXIS} tickLine={false} axisLine={{ stroke: GRID }} />
              <YAxis stroke={AXIS} tickLine={false} axisLine={false} tickFormatter={(v) => `${Math.round(Number(v) * 100)}%`} domain={[0, 1]} />
              <Tooltip {...tooltipStyle} cursor={{ fill: "rgba(148,163,184,0.08)" }} formatter={(v: number, n: string) => [`${(Number(v) * 100).toFixed(1)}%`, n]} />
              {keys.map((k, i) => (
                <Bar key={k} dataKey={k} stackId="s" fill={colors[i]} stroke="#151F30" strokeWidth={1} isAnimationActive={false} />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
      </CardContent>
    </Card>
  );
}

export function DataTable({ data, columns, format }: { data: Row[]; columns: { key: string; label: string; format?: (v: number) => string }[]; format?: (v: number) => string }) {
  return (
    <div className="max-h-72 overflow-auto rounded-md border border-line">
      <table className="w-full text-xs">
        <thead className="sticky top-0 bg-sidebar text-muted">
          <tr>
            {columns.map((c) => (
              <th key={c.key} className="px-2 py-1.5 text-left font-medium">
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.map((r, i) => (
            <tr key={i} className="border-t border-line/60">
              {columns.map((c, j) => {
                const v = r[c.key];
                return (
                  <td key={c.key} className="px-2 py-1 tabular-nums">
                    {typeof v === "number" ? (j === 0 ? v : c.format ? c.format(v) : format ? format(v) : fmtNumber(v, 2)) : (v ?? "–")}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
