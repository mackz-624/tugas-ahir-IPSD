import pandas as pd
import plotly.express as px
import psycopg2
import streamlit as st

# ============================================================================
# KONFIGURASI HALAMAN
# ============================================================================
st.set_page_config(
    page_title="Time-Windowed Earthquake Data Platform",
    page_icon="🌍",
    layout="wide",
)

MAG_ORDER = ["Minor", "Light", "Moderate", "Strong"]
DEPTH_ORDER = ["Shallow", "Intermediate", "Deep"]
DEPTH_COLORS = {
    "Shallow": "#ef4444",
    "Intermediate": "#f59e0b",
    "Deep": "#3b82f6",
}


# ============================================================================
# KONEKSI DATABASE AMAN (SESSION POOLER + STREAMLIT SECRETS)
# ============================================================================
def get_db_uri() -> str:
    uri = st.secrets.get("DB_URI", "")
    if not uri:
        st.error(
            "Secret `DB_URI` belum dikonfigurasi. Tambahkan di "
            "Streamlit Cloud Settings -> Secrets."
        )
        st.stop()
    return uri


def query_df(sql: str, params: tuple | None = None) -> pd.DataFrame:
    uri = get_db_uri()
    ssl_kwargs = {} if "sslmode=" in uri else {"sslmode": "require"}
    conn = psycopg2.connect(uri, connect_timeout=15, **ssl_kwargs)
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
            cols = [desc[0] for desc in cur.description]
        return pd.DataFrame(rows, columns=cols)
    finally:
        conn.close()


@st.cache_data(ttl=300, show_spinner="Memuat data dari Supabase PostgreSQL...")
def load_warehouse_data() -> dict[str, pd.DataFrame]:
    df_fact = query_df(
        """
        SELECT
            event_id, event_time_utc, event_date_utc, event_hour_utc,
            day_of_week, latitude, longitude, depth_km, magnitude,
            mag_type, magnitude_category, depth_category, place_raw,
            region_country, event_type, tsunami_flag, alert_level,
            significance, felt_reports, status, last_run_id
        FROM fact_earthquakes
        ORDER BY event_time_utc DESC;
        """
    )
    df_audit = query_df(
        """
        SELECT
            run_id, window_start_utc, window_end_utc, raw_count,
            clean_count, rejected_count, upserted_count,
            execution_duration_sec, status, error_message, created_at_utc
        FROM pipeline_run_audit
        ORDER BY created_at_utc DESC;
        """
    )
    # Hanya menarik agregat penolakan (bukan raw_payload JSONB agar hemat memori)
    df_quarantine = query_df(
        """
        SELECT run_id, failed_rule, COUNT(*)::int AS rejected_count
        FROM fact_earthquakes_quarantine
        GROUP BY run_id, failed_rule
        ORDER BY run_id DESC, rejected_count DESC;
        """
    )
    df_agg_mag = query_df(
        "SELECT * FROM agg_by_magnitude ORDER BY event_count DESC;"
    )
    df_agg_depth = query_df(
        "SELECT * FROM agg_by_depth ORDER BY event_count DESC;"
    )
    df_agg_dh = query_df(
        """
        SELECT * FROM agg_daily_hourly_utc
        ORDER BY event_date_utc, event_hour_utc;
        """
    )
    df_agg_region = query_df(
        "SELECT * FROM agg_by_region ORDER BY event_count DESC;"
    )

    if not df_fact.empty:
        df_fact["event_time_utc"] = pd.to_datetime(df_fact["event_time_utc"], utc=True)
        df_fact["event_date_utc"] = pd.to_datetime(df_fact["event_date_utc"]).dt.date
        df_fact["tsunami_label"] = df_fact["tsunami_flag"].map(
            {True: "Ya (Tsunami Flag)", False: "Tidak"}
        )

    if not df_audit.empty:
        df_audit["window_start_utc"] = pd.to_datetime(df_audit["window_start_utc"], utc=True)
        df_audit["window_end_utc"] = pd.to_datetime(df_audit["window_end_utc"], utc=True)
        df_audit["created_at_utc"] = pd.to_datetime(df_audit["created_at_utc"], utc=True)

    return {
        "fact": df_fact,
        "audit": df_audit,
        "quarantine": df_quarantine,
        "agg_mag": df_agg_mag,
        "agg_depth": df_agg_depth,
        "agg_dh": df_agg_dh,
        "agg_region": df_agg_region,
    }


# ============================================================================
# LOAD DATA
# ============================================================================
try:
    data = load_warehouse_data()
except Exception as exc:
    st.error(f"Gagal terhubung ke Supabase PostgreSQL: {exc}")
    st.stop()

df_fact = data["fact"]
df_audit = data["audit"]
df_quarantine = data["quarantine"]
df_agg_mag = data["agg_mag"]
df_agg_depth = data["agg_depth"]
df_agg_region = data["agg_region"]

if df_fact.empty:
    st.warning("Tabel `fact_earthquakes` masih kosong. Jalankan pipeline Colab terlebih dahulu.")
    st.stop()

# ============================================================================
# HEADER & SIDEBAR FILTER
# ============================================================================
st.title("🌍 Time-Windowed Earthquake Data Platform")
if not df_audit.empty:
    latest_run = df_audit.iloc[0]
    st.caption(
        f"Window UTC terakhir: `{latest_run['window_start_utc'].strftime('%Y-%m-%d %H:%M:%SZ')}` "
        f"s/d `{latest_run['window_end_utc'].strftime('%Y-%m-%d %H:%M:%SZ')}` "
        f"| Run terakhir: `{latest_run['run_id']}` ({latest_run['status']})"
    )

st.sidebar.header("🔎 Filter Dashboard")

if st.sidebar.button("🔄 Refresh Data dari Database", use_container_width=True):
    st.cache_data.clear()
    st.rerun()

# 1. Filter Rentang Tanggal & Jam UTC
min_date = df_fact["event_date_utc"].min()
max_date = df_fact["event_date_utc"].max()
date_selection = st.sidebar.date_input(
    "Rentang Tanggal (UTC)",
    value=(min_date, max_date),
    min_value=min_date,
    max_value=max_date,
)
if isinstance(date_selection, (list, tuple)) and len(date_selection) == 2:
    start_date, end_date = date_selection
elif isinstance(date_selection, (list, tuple)) and len(date_selection) == 1:
    start_date = end_date = date_selection[0]
else:
    start_date = end_date = date_selection

hour_range = st.sidebar.slider(
    "Filter Jam UTC (dalam hari)",
    min_value=0,
    max_value=23,
    value=(0, 23),
)

# 2. Filter Negara / Wilayah (searchable multiselect)
all_regions = sorted(df_fact["region_country"].dropna().unique().tolist())
selected_regions = st.sidebar.multiselect(
    "Negara / Wilayah",
    options=all_regions,
    default=[],
    help="Kosongkan untuk menampilkan semua negara/wilayah.",
)

# 3. Filter Magnitudo (numerik + kategorikal)
st.sidebar.subheader("Magnitudo")
mag_min = float(df_fact["magnitude"].min())
mag_max = float(df_fact["magnitude"].max())
if mag_min < mag_max:
    mag_range = st.sidebar.slider(
        "Rentang Magnitudo",
        min_value=round(mag_min, 2),
        max_value=round(mag_max, 2),
        value=(round(mag_min, 2), round(mag_max, 2)),
        step=0.1,
    )
else:
    mag_range = (mag_min, mag_max)

avail_mag_cats = [c for c in MAG_ORDER if c in df_fact["magnitude_category"].unique()]
selected_mag_cats = st.sidebar.multiselect(
    "Magnitude Category",
    options=avail_mag_cats,
    default=avail_mag_cats,
)

# 4. Filter Kedalaman (numerik + kategorikal)
st.sidebar.subheader("Kedalaman (km)")
depth_min = float(df_fact["depth_km"].min())
depth_max = float(df_fact["depth_km"].max())
if depth_min < depth_max:
    depth_range = st.sidebar.slider(
        "Rentang Kedalaman (km)",
        min_value=round(depth_min, 1),
        max_value=round(depth_max, 1),
        value=(round(depth_min, 1), round(depth_max, 1)),
        step=1.0,
    )
else:
    depth_range = (depth_min, depth_max)

avail_depth_cats = [c for c in DEPTH_ORDER if c in df_fact["depth_category"].unique()]
selected_depth_cats = st.sidebar.multiselect(
    "Depth Category",
    options=avail_depth_cats,
    default=avail_depth_cats,
)

# 5. Filter Risiko Domain
st.sidebar.subheader("Risiko Domain")
tsunami_opt = st.sidebar.selectbox(
    "Flag Tsunami",
    options=["Semua", "Hanya Tsunami Flag (True)", "Tanpa Tsunami Flag (False)"],
)

all_alerts = sorted(df_fact["alert_level"].dropna().unique().tolist())
selected_alerts = st.sidebar.multiselect(
    "Alert Level",
    options=all_alerts,
    default=all_alerts,
)

all_types = sorted(df_fact["event_type"].dropna().unique().tolist())
selected_types = st.sidebar.multiselect(
    "Event Type",
    options=all_types,
    default=all_types,
)

# ============================================================================
# TERAPKAN FILTER
# ============================================================================
mask = (
    (df_fact["event_date_utc"] >= start_date)
    & (df_fact["event_date_utc"] <= end_date)
    & (df_fact["event_hour_utc"] >= hour_range[0])
    & (df_fact["event_hour_utc"] <= hour_range[1])
    & (df_fact["magnitude"] >= mag_range[0])
    & (df_fact["magnitude"] <= mag_range[1])
    & (df_fact["magnitude_category"].isin(selected_mag_cats))
    & (df_fact["depth_km"] >= depth_range[0])
    & (df_fact["depth_km"] <= depth_range[1])
    & (df_fact["depth_category"].isin(selected_depth_cats))
    & (df_fact["alert_level"].isin(selected_alerts))
    & (df_fact["event_type"].isin(selected_types))
)
if selected_regions:
    mask &= df_fact["region_country"].isin(selected_regions)
if tsunami_opt == "Hanya Tsunami Flag (True)":
    mask &= df_fact["tsunami_flag"]
elif tsunami_opt == "Tanpa Tsunami Flag (False)":
    mask &= ~df_fact["tsunami_flag"]

df_f = df_fact.loc[mask].copy()

# ============================================================================
# KARTU KPI (HASIL FILTER VS TOTAL DATABASE)
# ============================================================================
total_db_events = len(df_fact)
filtered_events = len(df_f)
total_db_tsunami = int(df_fact["tsunami_flag"].sum())
filtered_tsunami = int(df_f["tsunami_flag"].sum()) if filtered_events > 0 else 0
filtered_regions_cnt = df_f["region_country"].nunique() if filtered_events > 0 else 0
total_db_regions = df_fact["region_country"].nunique()

k1, k2, k3, k4, k5 = st.columns(5)
k1.metric(
    "Event (Filter / Total DB)",
    f"{filtered_events:,}",
    delta=f"dari {total_db_events:,} di DB",
    delta_color="off",
)
k2.metric(
    "Magnitudo Rata-rata",
    f"{df_f['magnitude'].mean():.2f}" if filtered_events > 0 else "-",
    delta=f"Maks {df_f['magnitude'].max():.2f}" if filtered_events > 0 else None,
    delta_color="off",
)
k3.metric(
    "Kedalaman Rata-rata",
    f"{df_f['depth_km'].mean():.1f} km" if filtered_events > 0 else "-",
    delta=f"DB: {df_fact['depth_km'].mean():.1f} km",
    delta_color="off",
)
k4.metric(
    "Event Tsunami Flag",
    f"{filtered_tsunami:,}",
    delta=f"dari {total_db_tsunami:,} di DB",
    delta_color="off",
)
k5.metric(
    "Negara / Wilayah Aktif",
    f"{filtered_regions_cnt:,}",
    delta=f"dari {total_db_regions:,} di DB",
    delta_color="off",
)

# ============================================================================
# MULTI-VIEW TABS
# ============================================================================
tab1, tab2, tab3, tab4 = st.tabs(
    [
        "📈 Tren & Distribusi",
        "🌍 Peta & Wilayah",
        "🔎 Data Explorer",
        "🛡️ Audit Pipeline & Quality",
    ]
)

# --- TAB 1: TREN & DISTRIBUSI ---
with tab1:
    if df_f.empty:
        st.warning("Tidak ada event yang cocok dengan kombinasi filter saat ini.")
    else:
        col_a, col_b = st.columns(2)

        with col_a:
            daily_df = (
                df_f.groupby("event_date_utc", as_index=False)
                .agg(
                    event_count=("event_id", "count"),
                    avg_mag=("magnitude", "mean"),
                    max_mag=("magnitude", "max"),
                )
                .sort_values("event_date_utc")
            )
            daily_df["event_date_str"] = daily_df["event_date_utc"].astype(str)
            fig_daily = px.line(
                daily_df,
                x="event_date_str",
                y="event_count",
                markers=True,
                title="Tren Harian Jumlah Event (UTC)",
                labels={"event_date_str": "Tanggal UTC", "event_count": "Jumlah Event"},
                hover_data={"avg_mag": ":.2f", "max_mag": ":.2f"},
            )
            st.plotly_chart(fig_daily, use_container_width=True)

        with col_b:
            heat_df = (
                df_f.groupby(["event_date_utc", "event_hour_utc"])
                .size()
                .unstack(fill_value=0)
                .reindex(columns=list(range(24)), fill_value=0)
                .sort_index()
            )
            heat_df.index = heat_df.index.astype(str)
            fig_heat = px.imshow(
                heat_df,
                labels={"x": "Jam UTC", "y": "Tanggal UTC", "color": "Jumlah Event"},
                aspect="auto",
                color_continuous_scale="YlOrRd",
                title="Heatmap Aktivitas Gempa (Tanggal × Jam UTC)",
            )
            st.plotly_chart(fig_heat, use_container_width=True)

        col_c, col_d = st.columns(2)

        with col_c:
            mag_cat_df = (
                df_f.groupby("magnitude_category", as_index=False)
                .agg(event_count=("event_id", "count"))
            )
            fig_mag_cat = px.bar(
                mag_cat_df,
                x="magnitude_category",
                y="event_count",
                category_orders={"magnitude_category": MAG_ORDER},
                text_auto=True,
                title="Distribusi Tier Magnitudo (Filter Aktif)",
                labels={"magnitude_category": "Tier Magnitudo", "event_count": "Jumlah Event"},
                color="magnitude_category",
                color_discrete_sequence=px.colors.sequential.OrRd[2:],
            )
            fig_mag_cat.update_layout(showlegend=False)
            st.plotly_chart(fig_mag_cat, use_container_width=True)

        with col_d:
            depth_cat_df = (
                df_f.groupby("depth_category", as_index=False)
                .agg(event_count=("event_id", "count"))
            )
            fig_depth_cat = px.bar(
                depth_cat_df,
                x="depth_category",
                y="event_count",
                category_orders={"depth_category": DEPTH_ORDER},
                text_auto=True,
                title="Distribusi Zona Kedalaman (Filter Aktif)",
                labels={"depth_category": "Zona Kedalaman", "event_count": "Jumlah Event"},
                color="depth_category",
                color_discrete_map=DEPTH_COLORS,
            )
            fig_depth_cat.update_layout(showlegend=False)
            st.plotly_chart(fig_depth_cat, use_container_width=True)

        col_e, col_f = st.columns(2)
        with col_e:
            fig_hist_mag = px.histogram(
                df_f,
                x="magnitude",
                nbins=30,
                title="Histogram Nilai Magnitudo",
                labels={"magnitude": "Magnitudo", "count": "Frekuensi"},
            )
            st.plotly_chart(fig_hist_mag, use_container_width=True)

        with col_f:
            fig_scatter = px.scatter(
                df_f,
                x="depth_km",
                y="magnitude",
                color="depth_category",
                symbol="tsunami_label",
                category_orders={"depth_category": DEPTH_ORDER},
                color_discrete_map=DEPTH_COLORS,
                hover_data=["region_country", "significance", "alert_level", "event_time_utc"],
                title="Korelasi Kedalaman vs Magnitudo & Flag Tsunami",
                labels={
                    "depth_km": "Kedalaman (km)",
                    "magnitude": "Magnitudo",
                    "depth_category": "Zona Kedalaman",
                    "tsunami_label": "Tsunami Flag",
                },
                opacity=0.7,
            )
            st.plotly_chart(fig_scatter, use_container_width=True)

# --- TAB 2: PETA & WILAYAH ---
with tab2:
    if df_f.empty:
        st.warning("Tidak ada event yang cocok dengan kombinasi filter saat ini.")
    else:
        df_map = df_f.copy()
        df_map["marker_size"] = df_map["magnitude"].clip(lower=0.2) + 0.4
        fig_map = px.scatter_geo(
            df_map,
            lat="latitude",
            lon="longitude",
            color="depth_category",
            size="marker_size",
            size_max=18,
            category_orders={"depth_category": DEPTH_ORDER},
            color_discrete_map=DEPTH_COLORS,
            hover_name="place_raw",
            hover_data={
                "event_time_utc": True,
                "magnitude": ":.2f",
                "depth_km": ":.1f",
                "region_country": True,
                "tsunami_label": True,
                "alert_level": True,
                "marker_size": False,
            },
            projection="natural earth",
            title=f"Peta Episentrum Interaktif ({len(df_map):,} event)",
        )
        fig_map.update_layout(height=500, margin={"l": 0, "r": 0, "t": 40, "b": 0})
        st.plotly_chart(fig_map, use_container_width=True)

        st.subheader("Top 15 Negara / Wilayah Paling Terdampak (Filter Aktif)")
        top_reg = (
            df_f.groupby("region_country", as_index=False)
            .agg(
                event_count=("event_id", "count"),
                avg_magnitude=("magnitude", "mean"),
                max_magnitude=("magnitude", "max"),
                avg_depth_km=("depth_km", "mean"),
                tsunami_count=("tsunami_flag", "sum"),
                avg_significance=("significance", "mean"),
            )
            .sort_values("event_count", ascending=False)
            .head(15)
        )
        fig_reg = px.bar(
            top_reg.sort_values("event_count", ascending=True),
            x="event_count",
            y="region_country",
            orientation="h",
            text_auto=True,
            color="avg_magnitude",
            color_continuous_scale="Oranges",
            title="Jumlah Event per Wilayah (warna = rata-rata magnitudo)",
            labels={
                "event_count": "Jumlah Event",
                "region_country": "Negara / Wilayah",
                "avg_magnitude": "Avg Mag",
            },
        )
        st.plotly_chart(fig_reg, use_container_width=True)
        st.dataframe(top_reg, use_container_width=True, hide_index=True)

    with st.expander("Lihat Baseline Summary Table Warehouse (Seluruh Database)"):
        s1, s2 = st.columns(2)
        with s1:
            st.markdown("**`agg_by_magnitude`**")
            st.dataframe(df_agg_mag, use_container_width=True, hide_index=True)
        with s2:
            st.markdown("**`agg_by_depth`**")
            st.dataframe(df_agg_depth, use_container_width=True, hide_index=True)
        st.markdown("**`agg_by_region` (Top 20)**")
        st.dataframe(df_agg_region.head(20), use_container_width=True, hide_index=True)

# --- TAB 3: DATA EXPLORER ---
with tab3:
    if df_f.empty:
        st.warning("Tidak ada event yang cocok dengan kombinasi filter saat ini.")
    else:
        search_q = st.text_input(
            "Cari berdasarkan Event ID, deskripsi lokasi, atau negara/wilayah",
            placeholder="contoh: Alaska, Japan, us700...",
        )
        df_view = df_f.copy()
        if search_q.strip():
            q = search_q.strip()
            mask_q = (
                df_view["event_id"].astype(str).str.contains(q, case=False, na=False, regex=False)
                | df_view["place_raw"].astype(str).str.contains(q, case=False, na=False, regex=False)
                | df_view["region_country"].astype(str).str.contains(q, case=False, na=False, regex=False)
            )
            df_view = df_view.loc[mask_q]

        display_cols = [
            "event_id", "event_time_utc", "region_country", "place_raw",
            "magnitude", "magnitude_category", "depth_km", "depth_category",
            "tsunami_flag", "alert_level", "significance", "event_type", "status",
        ]
        st.caption(f"Menampilkan {len(df_view):,} baris.")
        st.dataframe(df_view[display_cols], use_container_width=True, hide_index=True)

        csv_bytes = df_view[display_cols].to_csv(index=False).encode("utf-8")
        st.download_button(
            "⬇️ Unduh Hasil Filter (.csv)",
            data=csv_bytes,
            file_name="earthquakes_filtered_utc.csv",
            mime="text/csv",
        )

# --- TAB 4: AUDIT PIPELINE & DATA QUALITY ---
with tab4:
    st.subheader("Riwayat Eksekusi Pipeline (`pipeline_run_audit`)")
    if df_audit.empty:
        st.info("Belum ada riwayat run.")
    else:
        st.dataframe(df_audit, use_container_width=True, hide_index=True)

    st.subheader("Analisis Quarantine per Aturan Validasi (`fact_earthquakes_quarantine`)")
    if df_quarantine.empty:
        st.info("Tidak ada record yang dikarantina.")
    else:
        run_ids = df_quarantine["run_id"].unique().tolist()
        chosen_run = st.selectbox(
            "Pilih `run_id` untuk melihat breakdown penolakan (menghindari penjumlahan ganda saat re-run):",
            options=run_ids,
            index=0,
        )
        df_q_run = df_quarantine[df_quarantine["run_id"] == chosen_run]
        fig_q = px.bar(
            df_q_run,
            x="failed_rule",
            y="rejected_count",
            text_auto=True,
            title=f"Jumlah Record Ditolak per Aturan — {chosen_run}",
            labels={"failed_rule": "Aturan Gagal", "rejected_count": "Jumlah Record"},
        )
        st.plotly_chart(fig_q, use_container_width=True)
        st.dataframe(df_q_run, use_container_width=True, hide_index=True)
