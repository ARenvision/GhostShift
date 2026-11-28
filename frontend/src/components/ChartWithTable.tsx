// Requirements 16.10, 18.4: a chart plus a toggleable table of the same values.
// Series are told apart by label (and the legend), never by color alone.
import { useId, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

export interface ChartSeries<T extends object> {
  key: keyof T & string;
  label: string;
  unit: string;
}

export interface ChartWithTableProps<T extends object> {
  title: string;
  data: readonly T[];
  series: readonly ChartSeries<T>[];
  xKey: keyof T & string;
  chart: "bar" | "line";
  /** Series known to have no values (for example an unavailable forecast): left out of the chart, legend, and table. */
  omitSeries?: readonly string[];
  /** Use the caller's semantic series order instead of alphabetically sorting legend labels. */
  preserveSeriesOrder?: boolean;
}

// Light tones for the dark panels: each has at least 4.5:1 contrast on the panel color.
const PALETTE = ["#6fa8ff", "#f0a24a", "#3fcf8e", "#c09cff"];
const AXIS = { fill: "#c3cad3", fontSize: 13 };
const GRID = "#39414c";
const TOOLTIP = {
  contentStyle: { background: "#1c2026", border: "1px solid #3a404a", color: "#e6e9ed" },
  labelStyle: { color: "#e6e9ed" },
  itemStyle: { color: "#e6e9ed" },
  cursor: { fill: "rgba(255, 255, 255, 0.06)" },
};
const legendText = (value: string) => <span style={{ color: "#e6e9ed" }}>{value}</span>;
const DASHES = ["", "6 3", "2 2", "8 3 2 3"];

export function ChartWithTable<T extends object>({
  title,
  data,
  series: allSeries,
  xKey,
  chart,
  omitSeries,
  preserveSeriesOrder = false,
}: ChartWithTableProps<T>) {
  let series = allSeries;
  const [showTable, setShowTable] = useState(false);
  const tableId = useId();
  const rows = data as readonly Record<string, unknown>[];
  // Series the caller knows are unavailable are left out of the chart, legend, and table, and named
  // in a note instead. Values that are still loading are not treated as unavailable.
  const omitted = series.filter((s) => omitSeries?.includes(s.key));
  series = series.filter((s) => !omitSeries?.includes(s.key));
  const seriesName = (s: ChartSeries<T>) => `${s.label} (${s.unit})`;
  // Typed accessor: Recharts' TypedDataKey cannot take a generic `keyof T`.
  const xAccessor = (row: Record<string, unknown>): string => String(row[xKey]);
  const valueAccessor = (key: keyof T & string) => (row: Record<string, unknown>): unknown => row[key];

  return (
    <section className="chart-with-table" aria-label={title}>
      <header>
        <h3>{title}</h3>
        <button
          type="button"
          aria-expanded={showTable}
          aria-controls={tableId}
          onClick={() => setShowTable((v) => !v)}
        >
          {showTable ? "Hide table" : "Show table"}
        </button>
      </header>
      <div role="img" aria-label={`${title}: ${series.map(seriesName).join(", ")}`}>
        <ResponsiveContainer width="100%" height={240} initialDimension={{ width: 480, height: 240 }}>
          {chart === "bar" ? (
            <BarChart data={rows as Record<string, unknown>[]}>
              <CartesianGrid strokeDasharray="3 3" stroke={GRID} />
              <XAxis dataKey={xAccessor} tick={AXIS} stroke={GRID} />
              <YAxis tick={AXIS} stroke={GRID} />
              <Tooltip {...TOOLTIP} />
              <Legend formatter={legendText} itemSorter={preserveSeriesOrder ? null : "value"} />
              {series.map((s, i) => (
                <Bar
                  key={s.key}
                  dataKey={valueAccessor(s.key)}
                  name={seriesName(s)}
                  fill={PALETTE[i % PALETTE.length]}
                  isAnimationActive={false}
                />
              ))}
            </BarChart>
          ) : (
            <LineChart data={rows as Record<string, unknown>[]}>
              <CartesianGrid strokeDasharray="3 3" stroke={GRID} />
              <XAxis dataKey={xAccessor} tick={AXIS} stroke={GRID} />
              <YAxis tick={AXIS} stroke={GRID} />
              <Tooltip {...TOOLTIP} />
              <Legend formatter={legendText} itemSorter={preserveSeriesOrder ? null : "value"} />
              {series.map((s, i) => (
                <Line
                  key={s.key}
                  dataKey={valueAccessor(s.key)}
                  name={seriesName(s)}
                  stroke={PALETTE[i % PALETTE.length]}
                  strokeDasharray={DASHES[i % DASHES.length]}
                  isAnimationActive={false}
                />
              ))}
            </LineChart>
          )}
        </ResponsiveContainer>
      </div>
      {omitted.length > 0 && (
        <p className="muted small">Not shown (unavailable): {omitted.map((s) => s.label).join(", ")}.</p>
      )}
      <div
        id={tableId}
        className="chart-table-scroll"
        hidden={!showTable}

      >
        {showTable && (
          <table>
            <caption>{title}</caption>
            <thead>
              <tr>
                <th scope="col">{xKey}</th>
                {series.map((s) => (
                  <th scope="col" key={s.key}>
                    {seriesName(s)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, i) => (
                <tr key={i}>
                  <th scope="row">{String(row[xKey])}</th>
                  {series.map((s) => (
                    <td key={s.key}>{String(row[s.key] ?? "")}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}

export default ChartWithTable;
