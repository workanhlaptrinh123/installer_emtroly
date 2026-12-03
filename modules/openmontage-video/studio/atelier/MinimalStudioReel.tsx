import React from "react";
import {
  AbsoluteFill,
  Sequence,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { loadFont as loadBeVietnamPro } from "@remotion/google-fonts/BeVietnamPro";

const { fontFamily } = loadBeVietnamPro("normal", {
  weights: ["400", "500", "600", "700", "800"],
  subsets: ["vietnamese", "latin"],
});

export interface StepItem {
  num: string;
  title: string;
  desc: string;
}

export interface WordToken {
  startSec: number;
  endSec: number;
  text: string;
}

export interface CaptionCue {
  startSec: number;
  endSec: number;
  text: string;
  words?: WordToken[];
}

export interface MinimalReelProps {
  aspectRatio?: "16:9" | "9:16";
  durationSeconds?: number;
  sceneDurations?: number[];
  hasHeroImage?: boolean;
  heroImageFile?: string;
  heroImageDataUrl?: string;
  tag: string;
  hookTitle: string;
  hookHighlight: string;
  hookSub: string;
  sectionHeadline: string;
  steps: StepItem[];
  spotlightTag?: string;
  statValue?: string;
  statLabel?: string;
  beforeLabel?: string;
  beforeText?: string;
  afterLabel?: string;
  afterText?: string;
  closingTitle: string;
  closingHighlight: string;
  closingSub: string;
  brandFooter: string;
  captions: CaptionCue[];
}

export const DEFAULT_MINIMAL_PROPS: MinimalReelProps = {
  aspectRatio: "16:9",
  durationSeconds: 16,
  sceneDurations: [4.2, 4.4, 4.0, 3.4],
  hasHeroImage: false,
  heroImageFile: "hero.jpg",
  tag: "TIÊU ĐIỂM HIỆU SUẤT",
  hookTitle: "Tối ưu công việc mỗi ngày",
  hookHighlight: "cùng AI",
  hookSub: "Biến quy trình lặp lại thành luồng tự động chính xác chỉ trong vài phút",
  sectionHeadline: "3 trụ cột triển khai thực tế",
  steps: [
    { num: "01", title: "Chuẩn hóa đầu vào", desc: "Gom biểu mẫu và dữ liệu lặp lại về một luồng thống nhất" },
    { num: "02", title: "Tự động xử lý", desc: "Giao AI tóm tắt, phân loại và soạn nháp theo tiêu chuẩn rõ ràng" },
    { num: "03", title: "Kiểm duyệt nhanh", desc: "Rà soát điểm mấu chốt trong 30 giây trước khi xuất bản" },
  ],
  spotlightTag: "HIỆU QUẢ ĐO LƯỜNG",
  statValue: "3.2×",
  statLabel: "Tốc độ hoàn thành đầu việc",
  beforeLabel: "TRƯỚC KHI ÁP DỤNG",
  beforeText: "Mất hàng giờ tổng hợp thủ công, dễ sót chi tiết quan trọng",
  afterLabel: "SAU KHI TỐI ƯU",
  afterText: "Báo cáo chuẩn xác trong vài phút, tập trung cho quyết định lớn",
  closingTitle: "Làm việc thông minh.",
  closingHighlight: "Bứt phá mỗi ngày.",
  closingSub: "Bắt đầu từ một quy trình nhỏ ngay hôm nay",
  brandFooter: "Em Trợ Lý · OpenMontage Studio",
  captions: [],
};

const COLORS = {
  bg: "#060B14",
  card: "rgba(15, 23, 42, 0.72)",
  cardSoft: "rgba(255, 255, 255, 0.045)",
  cardBorder: "rgba(148, 163, 184, 0.18)",
  text: "#F8FAFC",
  sub: "#CBD5E1",
  muted: "#94A3B8",
  warm: "#FF8A4C",
  gold: "#FACC15",
  cyan: "#38BDF8",
  emerald: "#34D399",
};

const ChapterBadge: React.FC<{ index: number; total: number; portrait: boolean }> = ({
  index,
  total,
  portrait,
}) => (
  <div
    style={{
      position: "absolute",
      top: portrait ? 58 : 38,
      right: portrait ? 54 : 58,
      padding: "8px 18px",
      borderRadius: 999,
      background: "rgba(10, 18, 34, 0.78)",
      border: "1px solid rgba(56, 189, 248, 0.35)",
      fontFamily,
      fontSize: portrait ? 20 : 18,
      fontWeight: 700,
      letterSpacing: 1.8,
      color: "#E0F2FE",
      zIndex: 20,
    }}
  >
    {`0${index} / 0${total}`}
  </div>
);

const HeroVisualPanel: React.FC<{
  props: MinimalReelProps;
  durFrames: number;
  portrait: boolean;
}> = ({ props, durFrames, portrait }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const panelIn = spring({ frame: Math.max(0, frame - 4), fps, config: { damping: 19, stiffness: 105 } });
  const kenBurns = interpolate(frame, [0, Math.max(30, durFrames)], [1.01, 1.08], {
    extrapolateRight: "clamp",
  });

  const boxWidth = portrait ? 880 : 680;
  const boxHeight = portrait ? 520 : 470;

  return (
    <div
      style={{
        width: boxWidth,
        height: boxHeight,
        borderRadius: 32,
        overflow: "hidden",
        position: "relative",
        background: "linear-gradient(145deg, rgba(15,23,42,0.95), rgba(8,47,73,0.75))",
        border: "1.5px solid rgba(56, 189, 248, 0.34)",
        boxShadow: "0 30px 70px rgba(0, 0, 0, 0.55)",
        opacity: panelIn,
        transform: `scale(${interpolate(panelIn, [0, 1], [0.94, 1])})`,
        flexShrink: 0,
      }}
    >
      {props.hasHeroImage && props.heroImageDataUrl ? (
        <img
          src={props.heroImageDataUrl}
          alt=""
          style={{
            width: "100%",
            height: "100%",
            objectFit: "cover",
            transform: `scale(${kenBurns})`,
          }}
        />
      ) : (
        <AbsoluteFill
          style={{
            justifyContent: "center",
            alignItems: "center",
            background:
              "radial-gradient(circle at 25% 25%, rgba(255,138,76,0.28), transparent 55%), radial-gradient(circle at 80% 75%, rgba(56,189,248,0.28), transparent 55%)",
            padding: 40,
          }}
        >
          <div
            style={{
              width: "86%",
              padding: "28px 32px",
              borderRadius: 24,
              background: "rgba(7, 12, 24, 0.78)",
              border: "1px solid rgba(255,255,255,0.14)",
            }}
          >
            <div style={{ display: "flex", gap: 10, marginBottom: 22 }}>
              <span style={{ width: 12, height: 12, borderRadius: 99, background: COLORS.warm }} />
              <span style={{ width: 12, height: 12, borderRadius: 99, background: COLORS.gold }} />
              <span style={{ width: 12, height: 12, borderRadius: 99, background: COLORS.emerald }} />
            </div>
            <div
              style={{
                fontFamily,
                fontSize: 34,
                fontWeight: 800,
                color: COLORS.cyan,
                marginBottom: 10,
              }}
            >
              {props.statValue || "1080p Studio"}
            </div>
            <div style={{ fontFamily, fontSize: 22, color: COLORS.sub, lineHeight: 1.4 }}>
              {props.statLabel || props.sectionHeadline}
            </div>
          </div>
        </AbsoluteFill>
      )}
      <div
        style={{
          position: "absolute",
          inset: 0,
          background:
            "linear-gradient(180deg, rgba(6,11,20,0.06) 55%, rgba(6,11,20,0.72) 100%)",
        }}
      />
      <div
        style={{
          position: "absolute",
          left: 24,
          bottom: 20,
          padding: "8px 18px",
          borderRadius: 999,
          background: "rgba(6, 11, 20, 0.82)",
          border: "1px solid rgba(56,189,248,0.28)",
          fontFamily,
          fontSize: 18,
          fontWeight: 600,
          color: "#E2E8F0",
        }}
      >
        {props.statValue ? `${props.statValue} · ${props.statLabel || "Chuẩn Studio"}` : "OpenMontage Studio"}
      </div>
    </div>
  );
};

const SceneOneHook: React.FC<{
  props: MinimalReelProps;
  durFrames: number;
  portrait: boolean;
}> = ({ props, durFrames, portrait }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const intro = spring({ frame, fps, config: { damping: 20, stiffness: 112 } });
  const subIn = spring({ frame: Math.max(0, frame - 7), fps, config: { damping: 22, stiffness: 102 } });
  const fadeOut = interpolate(frame, [Math.max(1, durFrames - 9), durFrames], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill
      style={{
        flexDirection: portrait ? "column" : "row",
        justifyContent: "center",
        alignItems: "center",
        gap: portrait ? 44 : 68,
        padding: portrait ? "110px 72px 210px" : "70px 110px 130px",
        opacity: fadeOut,
      }}
    >
      <ChapterBadge index={1} total={4} portrait={portrait} />
      <div
        style={{
          flex: 1,
          display: "flex",
          flexDirection: "column",
          alignItems: portrait ? "center" : "flex-start",
          textAlign: portrait ? "center" : "left",
          transform: `translateY(${interpolate(intro, [0, 1], [22, 0])}px)`,
        }}
      >
        <div
          style={{
            padding: "9px 22px",
            borderRadius: 999,
            background: "rgba(255, 138, 76, 0.14)",
            border: "1px solid rgba(255, 138, 76, 0.40)",
            color: COLORS.warm,
            fontFamily,
            fontSize: portrait ? 21 : 19,
            fontWeight: 700,
            letterSpacing: 2.0,
            marginBottom: 26,
          }}
        >
          {props.tag}
        </div>

        <div
          style={{
            fontFamily,
            fontSize: portrait ? 64 : 68,
            fontWeight: 800,
            color: COLORS.text,
            lineHeight: 1.15,
            letterSpacing: -1.4,
          }}
        >
          {props.hookTitle}{" "}
          <span
            style={{
              background: "linear-gradient(95deg, #FF8A4C 0%, #38BDF8 100%)",
              WebkitBackgroundClip: "text",
              WebkitTextFillColor: "transparent",
            }}
          >
            {props.hookHighlight}
          </span>
        </div>

        <div
          style={{
            marginTop: 24,
            fontFamily,
            fontSize: portrait ? 30 : 28,
            fontWeight: 400,
            color: COLORS.sub,
            maxWidth: portrait ? 860 : 820,
            lineHeight: 1.44,
            opacity: subIn,
          }}
        >
          {props.hookSub}
        </div>
      </div>

      <HeroVisualPanel props={props} durFrames={durFrames} portrait={portrait} />
    </AbsoluteFill>
  );
};

const SceneTwoFlow: React.FC<{
  props: MinimalReelProps;
  durFrames: number;
  portrait: boolean;
}> = ({ props, durFrames, portrait }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const headIn = spring({ frame, fps, config: { damping: 20, stiffness: 115 } });
  const fadeOut = interpolate(frame, [Math.max(1, durFrames - 9), durFrames], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill
      style={{
        justifyContent: "center",
        alignItems: "center",
        padding: portrait ? "110px 68px 210px" : "70px 110px 130px",
        opacity: fadeOut,
      }}
    >
      <ChapterBadge index={2} total={4} portrait={portrait} />
      <div
        style={{
          fontFamily,
          fontSize: portrait ? 50 : 52,
          fontWeight: 800,
          color: COLORS.text,
          letterSpacing: -0.9,
          marginBottom: portrait ? 42 : 46,
          textAlign: "center",
          opacity: headIn,
          transform: `translateY(${interpolate(headIn, [0, 1], [18, 0])}px)`,
        }}
      >
        {props.sectionHeadline}
      </div>

      <div
        style={{
          display: "flex",
          flexDirection: portrait ? "column" : "row",
          gap: 26,
          width: "100%",
          maxWidth: portrait ? 920 : 1620,
        }}
      >
        {props.steps.slice(0, 3).map((st, idx) => {
          const cardIn = spring({
            frame: Math.max(0, frame - 4 - idx * 5),
            fps,
            config: { damping: 18, stiffness: 118 },
          });
          const accent = idx === 0 ? COLORS.warm : idx === 1 ? COLORS.cyan : COLORS.emerald;
          return (
            <div
              key={st.num}
              style={{
                flex: 1,
                padding: portrait ? "32px 36px" : "38px 36px",
                borderRadius: 26,
                background: COLORS.card,
                border: `1.5px solid ${COLORS.cardBorder}`,
                borderTop: `4px solid ${accent}`,
                boxShadow: "0 20px 50px rgba(0, 0, 0, 0.38)",
                opacity: cardIn,
                transform: `translateY(${interpolate(cardIn, [0, 1], [24, 0])}px)`,
              }}
            >
              <div
                style={{
                  display: "inline-block",
                  padding: "6px 16px",
                  borderRadius: 999,
                  background: "rgba(255,255,255,0.07)",
                  color: accent,
                  fontFamily,
                  fontSize: 19,
                  fontWeight: 700,
                  marginBottom: 16,
                }}
              >
                {`BƯỚC ${st.num}`}
              </div>
              <div
                style={{
                  fontFamily,
                  fontSize: portrait ? 35 : 33,
                  fontWeight: 700,
                  color: COLORS.text,
                  marginBottom: 10,
                  lineHeight: 1.24,
                }}
              >
                {st.title}
              </div>
              <div
                style={{
                  fontFamily,
                  fontSize: portrait ? 25 : 24,
                  fontWeight: 400,
                  color: COLORS.sub,
                  lineHeight: 1.44,
                }}
              >
                {st.desc}
              </div>
            </div>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};

const SceneThreeSpotlight: React.FC<{
  props: MinimalReelProps;
  durFrames: number;
  portrait: boolean;
}> = ({ props, durFrames, portrait }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const inAnim = spring({ frame, fps, config: { damping: 19, stiffness: 112 } });
  const rightIn = spring({ frame: Math.max(0, frame - 7), fps, config: { damping: 19, stiffness: 112 } });
  const fadeOut = interpolate(frame, [Math.max(1, durFrames - 9), durFrames], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill
      style={{
        justifyContent: "center",
        alignItems: "center",
        padding: portrait ? "110px 68px 210px" : "70px 120px 130px",
        opacity: fadeOut,
      }}
    >
      <ChapterBadge index={3} total={4} portrait={portrait} />
      <div
        style={{
          padding: "8px 20px",
          borderRadius: 999,
          background: "rgba(56, 189, 248, 0.14)",
          border: "1px solid rgba(56, 189, 248, 0.38)",
          color: COLORS.cyan,
          fontFamily,
          fontSize: 19,
          fontWeight: 700,
          letterSpacing: 1.8,
          marginBottom: 32,
        }}
      >
        {props.spotlightTag || "GIÁ TRỊ THỰC TẾ"}
      </div>

      <div
        style={{
          display: "flex",
          flexDirection: portrait ? "column" : "row",
          gap: 30,
          width: "100%",
          maxWidth: portrait ? 920 : 1560,
          alignItems: "stretch",
        }}
      >
        {/* KPI Metric Card */}
        <div
          style={{
            flex: portrait ? undefined : 0.85,
            padding: portrait ? "36px 40px" : "46px 44px",
            borderRadius: 28,
            background: "linear-gradient(145deg, rgba(14, 116, 144, 0.34), rgba(15, 23, 42, 0.88))",
            border: "1.5px solid rgba(56, 189, 248, 0.45)",
            display: "flex",
            flexDirection: "column",
            justifyContent: "center",
            alignItems: portrait ? "center" : "flex-start",
            textAlign: portrait ? "center" : "left",
            opacity: inAnim,
            transform: `translateY(${interpolate(inAnim, [0, 1], [24, 0])}px)`,
          }}
        >
          <div
            style={{
              fontFamily,
              fontSize: portrait ? 86 : 96,
              fontWeight: 800,
              color: COLORS.gold,
              lineHeight: 1.05,
              letterSpacing: -2,
            }}
          >
            {props.statValue || "3×"}
          </div>
          <div
            style={{
              marginTop: 14,
              fontFamily,
              fontSize: portrait ? 30 : 30,
              fontWeight: 700,
              color: COLORS.text,
              lineHeight: 1.3,
            }}
          >
            {props.statLabel || "Hiệu suất triển khai"}
          </div>
        </div>

        {/* Before -> After Transformation */}
        <div
          style={{
            flex: 1.35,
            display: "flex",
            flexDirection: "column",
            gap: 20,
            justifyContent: "center",
            opacity: rightIn,
            transform: `translateY(${interpolate(rightIn, [0, 1], [24, 0])}px)`,
          }}
        >
          <div
            style={{
              padding: "26px 32px",
              borderRadius: 24,
              background: "rgba(255, 255, 255, 0.04)",
              border: "1px solid rgba(255, 255, 255, 0.12)",
            }}
          >
            <div style={{ fontFamily, fontSize: 18, fontWeight: 700, color: COLORS.muted, letterSpacing: 1.4, marginBottom: 8 }}>
              {props.beforeLabel || "CÁCH LÀM CŨ"}
            </div>
            <div style={{ fontFamily, fontSize: portrait ? 26 : 25, color: COLORS.sub, lineHeight: 1.4 }}>
              {props.beforeText || "Thao tác thủ công rời rạc, tốn nhiều thời gian kiểm tra"}
            </div>
          </div>

          <div
            style={{
              padding: "28px 32px",
              borderRadius: 24,
              background: "linear-gradient(135deg, rgba(52, 211, 153, 0.16), rgba(15, 23, 42, 0.86))",
              border: "1.5px solid rgba(52, 211, 153, 0.48)",
            }}
          >
            <div style={{ fontFamily, fontSize: 18, fontWeight: 700, color: COLORS.emerald, letterSpacing: 1.4, marginBottom: 8 }}>
              {props.afterLabel || "GIẢI PHÁP MỚI"}
            </div>
            <div style={{ fontFamily, fontSize: portrait ? 27 : 26, fontWeight: 600, color: COLORS.text, lineHeight: 1.4 }}>
              {props.afterText || "Quy trình chuẩn hóa rõ ràng, kết quả đồng nhất và nhanh chóng"}
            </div>
          </div>
        </div>
      </div>
    </AbsoluteFill>
  );
};

const SceneFourOutro: React.FC<{
  props: MinimalReelProps;
  portrait: boolean;
}> = ({ props, portrait }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const enter = spring({ frame, fps, config: { damping: 19, stiffness: 110 } });

  return (
    <AbsoluteFill
      style={{
        justifyContent: "center",
        alignItems: "center",
        padding: portrait ? "100px 76px 210px" : "60px 180px 130px",
        opacity: enter,
        transform: `scale(${interpolate(enter, [0, 1], [0.95, 1])})`,
      }}
    >
      <ChapterBadge index={4} total={4} portrait={portrait} />
      <div
        style={{
          width: 82,
          height: 82,
          borderRadius: 24,
          background: "linear-gradient(135deg, rgba(255,138,76,0.24), rgba(56,189,248,0.20))",
          border: "1.5px solid rgba(255,255,255,0.20)",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          marginBottom: 30,
        }}
      >
        <svg width="40" height="40" viewBox="0 0 24 24" fill="none">
          <rect x="3" y="8" width="18" height="12" rx="2.5" stroke="#F8FAFC" strokeWidth="1.8" />
          <path d="M3 8L5.5 4H20.5L18 8H3Z" fill="#FF8A4C" />
          <polygon points="10,11.5 10,16.5 14.8,14" fill="#38BDF8" />
        </svg>
      </div>

      <div
        style={{
          fontFamily,
          fontSize: portrait ? 64 : 74,
          fontWeight: 800,
          color: COLORS.text,
          textAlign: "center",
          lineHeight: 1.16,
          letterSpacing: -1.4,
        }}
      >
        {props.closingTitle}{" "}
        <span style={{ color: COLORS.cyan }}>{props.closingHighlight}</span>
      </div>

      <div
        style={{
          marginTop: 22,
          fontFamily,
          fontSize: portrait ? 29 : 30,
          fontWeight: 400,
          color: COLORS.sub,
          textAlign: "center",
          maxWidth: portrait ? 860 : 1080,
          lineHeight: 1.42,
        }}
      >
        {props.closingSub}
      </div>

      <div
        style={{
          marginTop: 34,
          padding: "10px 26px",
          borderRadius: 999,
          background: "rgba(255,255,255,0.06)",
          border: `1px solid ${COLORS.cardBorder}`,
          fontFamily,
          fontSize: 20,
          fontWeight: 600,
          color: COLORS.text,
        }}
      >
        {props.brandFooter}
      </div>
    </AbsoluteFill>
  );
};

export const MinimalStudioReel: React.FC<MinimalReelProps> = (rawProps) => {
  const props = { ...DEFAULT_MINIMAL_PROPS, ...rawProps };
  const frame = useCurrentFrame();
  const { fps, durationInFrames, width, height } = useVideoConfig();
  const portrait = height > width;
  const currentSec = frame / fps;

  const durs =
    props.sceneDurations && props.sceneDurations.length === 4
      ? props.sceneDurations
      : [0.27, 0.29, 0.24, 0.20].map((r) => (durationInFrames / fps) * r);

  const f1 = Math.max(15, Math.round(durs[0] * fps));
  const f2 = Math.max(15, Math.round(durs[1] * fps));
  const f3 = Math.max(15, Math.round(durs[2] * fps));
  const f4 = Math.max(15, durationInFrames - f1 - f2 - f3);

  const driftX = interpolate(frame, [0, durationInFrames], [-60, 70]);
  const driftY = interpolate(frame, [0, durationInFrames], [-30, 45]);
  const progress = (frame / Math.max(1, durationInFrames - 1)) * 100;

  const activeCue = (props.captions || []).find(
    (c) => currentSec >= c.startSec && currentSec < c.endSec
  );

  return (
    <AbsoluteFill style={{ backgroundColor: COLORS.bg, overflow: "hidden" }}>
      {/* Soft Aurora Studio Lighting */}
      <div
        style={{
          position: "absolute",
          width: 1150,
          height: 1150,
          borderRadius: "50%",
          top: -420 + driftY,
          left: -260 + driftX,
          background: "radial-gradient(circle, rgba(255,138,76,0.16) 0%, rgba(255,138,76,0) 68%)",
        }}
      />
      <div
        style={{
          position: "absolute",
          width: 1200,
          height: 1200,
          borderRadius: "50%",
          bottom: -460 - driftY,
          right: -260 - driftX,
          background: "radial-gradient(circle, rgba(56,189,248,0.15) 0%, rgba(56,189,248,0) 68%)",
        }}
      />

      <Sequence from={0} durationInFrames={f1}>
        <SceneOneHook props={props} durFrames={f1} portrait={portrait} />
      </Sequence>
      <Sequence from={f1} durationInFrames={f2}>
        <SceneTwoFlow props={props} durFrames={f2} portrait={portrait} />
      </Sequence>
      <Sequence from={f1 + f2} durationInFrames={f3}>
        <SceneThreeSpotlight props={props} durFrames={f3} portrait={portrait} />
      </Sequence>
      <Sequence from={f1 + f2 + f3} durationInFrames={f4}>
        <SceneFourOutro props={props} portrait={portrait} />
      </Sequence>

      {/* Word-Highlighted Karaoke Subtitle Pill */}
      {activeCue && (
        <div
          style={{
            position: "absolute",
            bottom: portrait ? 96 : 38,
            left: portrait ? 54 : 110,
            right: portrait ? 54 : 110,
            display: "flex",
            justifyContent: "center",
            zIndex: 30,
          }}
        >
          <div
            style={{
              padding: "13px 28px",
              borderRadius: 22,
              background: "rgba(6, 11, 20, 0.86)",
              border: "1.5px solid rgba(255, 255, 255, 0.14)",
              boxShadow: "0 14px 36px rgba(0, 0, 0, 0.55)",
              fontFamily,
              fontSize: portrait ? 28 : 25,
              fontWeight: 600,
              color: "#F1F5F9",
              textAlign: "center",
              lineHeight: 1.35,
            }}
          >
            {activeCue.words && activeCue.words.length > 0
              ? activeCue.words.map((w, idx) => {
                  const active = currentSec >= w.startSec && currentSec < w.endSec;
                  return (
                    <span
                      key={idx}
                      style={{
                        display: "inline-block",
                        margin: "0 5px",
                        color: active ? COLORS.gold : "#F8FAFC",
                        textShadow: active ? "0 0 14px rgba(250, 204, 21, 0.42)" : "none",
                      }}
                    >
                      {w.text}
                    </span>
                  );
                })
              : activeCue.text}
          </div>
        </div>
      )}

      {/* Studio Progress Bar */}
      <div
        style={{
          position: "absolute",
          bottom: 0,
          left: 0,
          right: 0,
          height: 5,
          background: "rgba(255,255,255,0.08)",
          zIndex: 40,
        }}
      >
        <div
          style={{
            height: "100%",
            width: `${progress}%`,
            background: "linear-gradient(90deg, #FF8A4C 0%, #FACC15 50%, #38BDF8 100%)",
          }}
        />
      </div>
    </AbsoluteFill>
  );
};
