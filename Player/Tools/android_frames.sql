-- Perfetto FrameTimeline. Choose one continuous foreground layer and process.
-- Default window starts 2 s after trace start. See docs/ANDROID_EGL_AUDIT.md E-049.
WITH
settings AS (SELECT start_ts + 2000000000 AS begin_ns FROM trace_bounds),
-- The app slice ends when rendering finishes. Use the corresponding
-- SurfaceFlinger display frame's end for the actual presentation time.
presentations AS (
  SELECT DISTINCT app.upid, app.layer_name, display.ts + display.dur AS t
  FROM actual_frame_timeline_slice app
  JOIN process p ON p.upid = app.upid
  JOIN actual_frame_timeline_slice display
    ON display.display_frame_token = app.display_frame_token
   AND display.surface_frame_token IS NULL
  WHERE p.name = 'com.refluxplayer.app'
    AND app.surface_frame_token IS NOT NULL AND app.layer_name IS NOT NULL
    AND app.dur >= 0 AND display.dur >= 0
    AND app.present_type IN ('On-time Present', 'Early Present', 'Late Present')
    AND display.present_type IN ('On-time Present', 'Early Present', 'Late Present')
),
intervals AS (
  SELECT upid, layer_name, t,
         t - lag(t) OVER (PARTITION BY upid, layer_name ORDER BY t) AS dt,
         lead(t) OVER (PARTITION BY upid, layer_name ORDER BY t) AS next_t
  FROM presentations
),
ranked AS (
  SELECT upid, layer_name, t, dt, next_t, begin_ns,
         row_number() OVER (PARTITION BY upid, layer_name ORDER BY dt) AS r,
         count(*) OVER (PARTITION BY upid, layer_name) AS n
  FROM intervals CROSS JOIN settings
  WHERE t >= begin_ns AND t < begin_ns + 30000000000
)
SELECT upid, layer_name, count(*) AS frames,
       (min(t) - begin_ns) / 1e6 AS first_offset_ms,
       (begin_ns + 30000000000 - max(t)) / 1e6 AS tail_ms,
       count(dt) = count(*) AND coalesce(max(next_t), 0) >= begin_ns + 30000000000 AS bracketed,
       count(*) / 30.0 AS fps,
       min(CASE WHEN r * 100 >= n * 50 THEN dt END) / 1e6 AS p50_ms,
       min(CASE WHEN r * 100 >= n * 95 THEN dt END) / 1e6 AS p95_ms,
       min(CASE WHEN r * 100 >= n * 99 THEN dt END) / 1e6 AS p99_ms,
       max(dt) / 1e6 AS max_ms
FROM ranked
GROUP BY upid, layer_name, begin_ns;
