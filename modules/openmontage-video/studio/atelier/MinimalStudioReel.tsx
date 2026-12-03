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

export interface CaptionCue {
  startSec: number;
  endSec: number;
  text: string;
}

export interface MinimalReelProps {
  aspectRatio?: "16:9" | "9:16";
  durationSeconds?: number;
  tag: string;
  hookTitle: string;
  hookHighlight: string;
  hookSub: string;
  sectionHeadline: string;
  steps: StepItem[];
  closingTitle: string;
  closingHighlight: string;
  closingSub: string;
  brandFooter: string;
  captions: CaptionCue[];
}

export const DEFAULT_MINIMAL_PROPS: MinimalReelProps = {
  aspectRatio: "16:9",
  durationSeconds: 10,
  tag: "OPENCLAW × TELEGRAM",
  hookTitle: "Nhắn một dòng trên",
  hookHighlight: "Telegram",
  hookSub: "Em Trợ Lý tự dựng video Full HD tinh gọn bằng OpenMontage",
  sectionHeadline: "3 bước tự động hoàn toàn",
  steps: [
    { num: "01", title: "Nhắn chủ đề", desc: "Gửi 1 câu ngắn gọn vào bot Telegram" },
    { num: "02", title: "Giọng Quang Huy", desc: "Tự lồng tiếng & dựng chuyển động mượt" },
    { num: "03", title: "Nhận ngay MP4", desc: "Trả video 1080p trực tiếp vào khung chat" },
  ],
  closingTitle: "Đơn giản. Tinh tế.",
  closingHighlight: "Chuẩn Studio.",
  closingSub: "Sẵn sàng trong Kho Ứng Dụng Em Trợ Lý",
  brandFooter: "Em Trợ Lý · OpenMontageInc Video",
  captions: [],
};

const COLORS = {
  bg: "#070A12",
  card: "rgba(255, 255, 255, 0.045)",
  cardBorder: "rgba(255, 255, 255, 0.10)",
  text: "#F8FAFC",
  sub: "#94A3B8",
  warm: "#FF7A45",
  cyan: "#38BDF8",
};

const SceneOneHook: React.FC<{
  props: MinimalReelProps;
  durFrames: number;
  portrait: boolean;
}> = ({ props, durFrames, portrait }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const intro = spring({ frame, fps, config: { damping: 20, stiffness: 110 } });
  const subIn = spring({ frame: Math.max(0, frame - 8), fps, config: { damping: 22, stiffness: 100 } });
  const fadeOut = interpolate(frame, [durFrames - 12, durFrames], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill
      style={{
        justifyContent: "center",
        alignItems: "center",
        padding: portrait ? "0 76px" : "0 180px",
        opacity: fadeOut,
        transform: `translateY(${interpolate(intro, [0, 1], [24, 0])}px)`,
      }}
    >
      <div
        style={{
          padding: "10px 24px",
          borderRadius: 999,
          background: "rgba(255, 122, 69, 0.12)",
          border: "1px solid rgba(255, 122, 69, 0.32)",
          color: COLORS.warm,
          fontFamily,
          fontSize: portrait ? 21 : 19,
          fontWeight: 700,
          letterSpacing: 2.2,
          marginBottom: 34,
          opacity: intro,
        }}
      >
        {props.tag}
      </div>

      <div
        style={{
          fontFamily,
          fontSize: portrait ? 76 : 90,
          fontWeight: 800,
          color: COLORS.text,
          textAlign: "center",
          lineHeight: 1.14,
          letterSpacing: -1.8,
        }}
      >
        {props.hookTitle}{" "}
        <span
          style={{
            background: "linear-gradient(95deg, #FF8A5B 0%, #38BDF8 100%)",
            WebkitBackgroundClip: "text",
            WebkitTextFillColor: "transparent",
          }}
        >
          {props.hookHighlight}
        </span>
      </div>

      <div
        style={{
          marginTop: 28,
          fontFamily,
          fontSize: portrait ? 32 : 34,
          fontWeight: 400,
          color: COLORS.sub,
          textAlign: "center",
          maxWidth: portrait ? 860 : 1120,
          lineHeight: 1.45,
          opacity: subIn,
          transform: `translateY(${interpolate(subIn, [0, 1], [16, 0])}px)`,
        }}
      >
        {props.hookSub}
      </div>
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
  const fadeOut = interpolate(frame, [durFrames - 12, durFrames], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill
      style={{
        justifyContent: "center",
        alignItems: "center",
        padding: portrait ? "0 72px" : "0 140px",
        opacity: fadeOut,
      }}
    >
      <div
        style={{
          fontFamily,
          fontSize: portrait ? 52 : 56,
          fontWeight: 700,
          color: COLORS.text,
          letterSpacing: -1,
          marginBottom: portrait ? 48 : 54,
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
          gap: 28,
          width: "100%",
          maxWidth: portrait ? 900 : 1560,
        }}
      >
        {props.steps.slice(0, 3).map((st, idx) => {
          const cardIn = spring({
            frame: Math.max(0, frame - 5 - idx * 6),
            fps,
            config: { damping: 18, stiffness: 115 },
          });
          const accent = idx === 0 ? COLORS.warm : idx === 1 ? COLORS.cyan : "#34D399";
          return (
            <div
              key={st.num}
              style={{
                flex: 1,
                padding: portrait ? "34px 38px" : "42px 38px",
                borderRadius: 28,
                background: COLORS.card,
                border: `1px solid ${COLORS.cardBorder}`,
                backdropFilter: "blur(16px)",
                opacity: cardIn,
                transform: `translateY(${interpolate(cardIn, [0, 1], [28, 0])}px)`,
              }}
            >
              <div
                style={{
                  display: "inline-block",
                  padding: "6px 16px",
                  borderRadius: 999,
                  background: "rgba(255,255,255,0.06)",
                  color: accent,
                  fontFamily,
                  fontSize: 20,
                  fontWeight: 700,
                  marginBottom: 20,
                }}
              >
                {st.num}
              </div>
              <div
                style={{
                  fontFamily,
                  fontSize: portrait ? 36 : 36,
                  fontWeight: 700,
                  color: COLORS.text,
                  marginBottom: 12,
                  letterSpacing: -0.5,
                }}
              >
                {st.title}
              </div>
              <div
                style={{
                  fontFamily,
                  fontSize: portrait ? 26 : 25,
                  fontWeight: 400,
                  color: COLORS.sub,
                  lineHeight: 1.45,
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

const SceneThreeOutro: React.FC<{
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
        padding: portrait ? "0 76px" : "0 180px",
        opacity: enter,
        transform: `scale(${interpolate(enter, [0, 1], [0.95, 1])})`,
      }}
    >
      <div
        style={{
          width: 78,
          height: 78,
          borderRadius: 22,
          background: "linear-gradient(135deg, rgba(255,122,69,0.22), rgba(56,189,248,0.18))",
          border: "1px solid rgba(255,255,255,0.16)",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          marginBottom: 32,
        }}
      >
        <svg width="38" height="38" viewBox="0 0 24 24" fill="none">
          <rect x="3" y="8" width="18" height="12" rx="2.5" stroke="#F8FAFC" strokeWidth="1.8" />
          <path d="M3 8L5.5 4H20.5L18 8H3Z" fill="#FF7A45" />
          <polygon points="10,11.5 10,16.5 14.8,14" fill="#38BDF8" />
        </svg>
      </div>

      <div
        style={{
          fontFamily,
          fontSize: portrait ? 68 : 80,
          fontWeight: 800,
          color: COLORS.text,
          textAlign: "center",
          lineHeight: 1.15,
          letterSpacing: -1.5,
        }}
      >
        {props.closingTitle}{" "}
        <span style={{ color: COLORS.cyan }}>{props.closingHighlight}</span>
      </div>

      <div
        style={{
          marginTop: 22,
          fontFamily,
          fontSize: portrait ? 30 : 32,
          fontWeight: 400,
          color: COLORS.sub,
          textAlign: "center",
        }}
      >
        {props.closingSub}
      </div>

      <div
        style={{
          marginTop: 36,
          padding: "10px 26px",
          borderRadius: 999,
          background: "rgba(255,255,255,0.05)",
          border: `1px solid ${COLORS.cardBorder}`,
          fontFamily,
          fontSize: 21,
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

  const s1Frames = Math.round(durationInFrames * 0.34);
  const s2Frames = Math.round(durationInFrames * 0.36);
  const s3Frames = Math.max(1, durationInFrames - s1Frames - s2Frames);

  const driftX = interpolate(frame, [0, durationInFrames], [-60, 70]);
  const driftY = interpolate(frame, [0, durationInFrames], [-30, 45]);
  const progress = (frame / Math.max(1, durationInFrames - 1)) * 100;

  const activeCue = (props.captions || []).find(
    (c) => currentSec >= c.startSec && currentSec < c.endSec
  );

  return (
    <AbsoluteFill style={{ backgroundColor: COLORS.bg, overflow: "hidden" }}>
      {/* Soft Aurora Lighting — Calm, Minimalist, Zero Grid Clutter */}
      <div
        style={{
          position: "absolute",
          width: 1100,
          height: 1100,
          borderRadius: "50%",
          top: -420 + driftY,
          left: -260 + driftX,
          background: "radial-gradient(circle, rgba(255,122,69,0.14) 0%, rgba(255,122,69,0) 68%)",
        }}
      />
      <div
        style={{
          position: "absolute",
          width: 1150,
          height: 1150,
          borderRadius: "50%",
          bottom: -460 - driftY,
          right: -260 - driftX,
          background: "radial-gradient(circle, rgba(56,189,248,0.13) 0%, rgba(56,189,248,0) 68%)",
        }}
      />

      <Sequence from={0} durationInFrames={s1Frames}>
        <SceneOneHook props={props} durFrames={s1Frames} portrait={portrait} />
      </Sequence>
      <Sequence from={s1Frames} durationInFrames={s2Frames}>
        <SceneTwoFlow props={props} durFrames={s2Frames} portrait={portrait} />
      </Sequence>
      <Sequence from={s1Frames + s2Frames} durationInFrames={s3Frames}>
        <SceneThreeOutro props={props} portrait={portrait} />
      </Sequence>

      {/* Clean Single-Line Subtitle Pill */}
      {activeCue && (
        <div
          style={{
            position: "absolute",
            bottom: portrait ? 110 : 48,
            left: 60,
            right: 60,
            display: "flex",
            justifyContent: "center",
          }}
        >
          <div
            style={{
              padding: "12px 28px",
              borderRadius: 999,
              background: "rgba(7, 10, 18, 0.78)",
              border: "1px solid rgba(255, 255, 255, 0.11)",
              fontFamily,
              fontSize: portrait ? 27 : 25,
              fontWeight: 500,
              color: "#F1F5F9",
              textAlign: "center",
            }}
          >
            {activeCue.text}
          </div>
        </div>
      )}

      {/* Whisper-Thin Progress Line */}
      <div
        style={{
          position: "absolute",
          bottom: 0,
          left: 0,
          right: 0,
          height: 4,
          background: "rgba(255,255,255,0.06)",
        }}
      >
        <div
          style={{
            height: "100%",
            width: `${progress}%`,
            background: "linear-gradient(90deg, #FF7A45 0%, #38BDF8 100%)",
          }}
        />
      </div>
    </AbsoluteFill>
  );
};
