import React from "react";
import {
  AbsoluteFill,
  Img,
  OffthreadVideo,
  Sequence,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import {
  BrandConfig,
  BrandWatermark,
  CaptionCue,
  DEFAULT_STUDIO_THEME,
  FONT_MONO,
  FONT_SANS,
  StudioCaptions,
  StudioTheme,
  hexAlpha,
  useStudioFonts,
} from "./StudioShared";

export interface TimelineCutMark {
  index: number;
  startSec: number;
  endSec: number;
  zoomScale: number;
  text?: string;
}

export interface CutawayOverlaySpec {
  id: string;
  startSec: number;
  endSec: number;
  videoFile?: string;
  imageFile?: string;
  imageDataUrl?: string;
  label?: string;
}

export interface CalloutOverlaySpec {
  id: string;
  startSec: number;
  endSec: number;
  badge?: string;
  title: string;
  subtitle?: string;
  position?: "top_left" | "top_right" | "lower_left";
}

export interface StudioFootageReelProps {
  aspectRatio: "16:9" | "9:16" | "1:1";
  durationSeconds: number;
  layout: "cutaway" | "split_vertical" | "pip";
  arollFile: string;
  screenFile?: string;
  speakerTitle?: string;
  speakerSubtitle?: string;
  timelineCuts: TimelineCutMark[];
  cutaways: CutawayOverlaySpec[];
  callouts: CalloutOverlaySpec[];
  captions: CaptionCue[];
  captionStyle?: "karaoke_glow" | "pop_hormozi" | "editorial_clean" | "none";
  theme: StudioTheme;
  brand?: BrandConfig;
}

export const DEFAULT_STUDIO_FOOTAGE_PROPS: StudioFootageReelProps = {
  aspectRatio: "9:16",
  durationSeconds: 12,
  layout: "cutaway",
  arollFile: "",
  screenFile: "",
  speakerTitle: "",
  speakerSubtitle: "",
  timelineCuts: [],
  cutaways: [],
  callouts: [],
  captions: [],
  captionStyle: "karaoke_glow",
  theme: DEFAULT_STUDIO_THEME,
};

const CutawayClipLayer: React.FC<{
  item: CutawayOverlaySpec;
  theme: StudioTheme;
  portrait: boolean;
}> = ({ item, theme, portrait }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const durFrames = Math.max(15, Math.round((item.endSec - item.startSec) * fps));
  const fadeIn = interpolate(frame, [0, 7], [0, 1], { extrapolateRight: "clamp" });
  const fadeOut = interpolate(frame, [durFrames - 8, durFrames], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const opacity = Math.min(fadeIn, fadeOut);
  const scale = interpolate(frame, [0, durFrames], [1.02, 1.09], { extrapolateRight: "clamp" });
  const imgSrc = (item.imageFile ? staticFile(item.imageFile) : "") || item.imageDataUrl || "";

  if (!item.videoFile && !imgSrc) return null;

  return (
    <AbsoluteFill style={{ opacity, zIndex: 18, overflow: "hidden", backgroundColor: "#060B16" }}>
      {item.videoFile ? (
        <OffthreadVideo
          muted
          src={staticFile(item.videoFile)}
          style={{
            width: "100%",
            height: "100%",
            objectFit: "cover",
            transform: `scale(${scale})`,
          }}
        />
      ) : (
        <Img
          src={imgSrc}
          style={{
            width: "100%",
            height: "100%",
            objectFit: "cover",
            transform: `scale(${scale})`,
          }}
        />
      )}

      {/* Subtle bottom vignette so subtitles remain crystal clear */}
      <AbsoluteFill
        style={{
          background: "linear-gradient(180deg, rgba(0,0,0,0.12) 0%, transparent 45%, rgba(6,11,22,0.72) 100%)",
        }}
      />

      {item.label && (
        <div
          style={{
            position: "absolute",
            top: portrait ? 128 : 52,
            right: portrait ? 48 : 64,
            padding: "8px 18px",
            borderRadius: 999,
            background: "rgba(6, 11, 22, 0.80)",
            border: `1px solid ${hexAlpha(theme.primary, 0.5)}`,
            backdropFilter: "blur(8px)",
            fontFamily: FONT_SANS,
            fontSize: 16,
            fontWeight: 700,
            color: "#F8FAFC",
          }}
        >
          {item.label}
        </div>
      )}
    </AbsoluteFill>
  );
};

const CalloutCardLayer: React.FC<{
  item: CalloutOverlaySpec;
  theme: StudioTheme;
  portrait: boolean;
}> = ({ item, theme, portrait }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const durFrames = Math.max(18, Math.round((item.endSec - item.startSec) * fps));
  const enter = spring({ frame, fps, config: { damping: 16, stiffness: 150 } });
  const exit = interpolate(frame, [durFrames - 9, durFrames], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const pos = item.position || "top_right";
  const posStyle: React.CSSProperties =
    pos === "lower_left"
      ? { left: portrait ? 46 : 64, bottom: portrait ? 245 : 138 }
      : pos === "top_left"
      ? { left: portrait ? 46 : 64, top: portrait ? 132 : 112 }
      : { right: portrait ? 46 : 64, top: portrait ? 132 : 112 };

  return (
    <div
      style={{
        position: "absolute",
        ...posStyle,
        maxWidth: portrait ? 680 : 540,
        padding: "18px 24px",
        borderRadius: 22,
        background: "rgba(7, 13, 26, 0.86)",
        border: `1.5px solid ${hexAlpha(theme.accent, 0.52)}`,
        boxShadow: `0 22px 48px rgba(0,0,0,0.48), 0 0 26px ${hexAlpha(theme.accent, 0.18)}`,
        backdropFilter: "blur(12px)",
        zIndex: 34,
        opacity: enter * exit,
        transform: `translateY(${interpolate(enter, [0, 1], [20, 0])}px) scale(${interpolate(
          enter,
          [0, 1],
          [0.94, 1]
        )})`,
      }}
    >
      {item.badge && (
        <div
          style={{
            fontFamily: FONT_MONO,
            fontSize: 14,
            fontWeight: 800,
            color: theme.accent,
            letterSpacing: 1.1,
            textTransform: "uppercase",
            marginBottom: 6,
          }}
        >
          ★ {item.badge}
        </div>
      )}
      <div
        style={{
          fontFamily: FONT_SANS,
          fontSize: portrait ? 28 : 24,
          fontWeight: 800,
          color: "#F8FAFC",
          lineHeight: 1.28,
        }}
      >
        {item.title}
      </div>
      {item.subtitle && (
        <div
          style={{
            marginTop: 6,
            fontFamily: FONT_SANS,
            fontSize: portrait ? 21 : 18,
            fontWeight: 500,
            color: "#CBD5E1",
            lineHeight: 1.38,
          }}
        >
          {item.subtitle}
        </div>
      )}
    </div>
  );
};

export const StudioFootageReel: React.FC<StudioFootageReelProps> = (rawProps) => {
  useStudioFonts();
  const props: StudioFootageReelProps = { ...DEFAULT_STUDIO_FOOTAGE_PROPS, ...rawProps };
  const theme: StudioTheme = { ...DEFAULT_STUDIO_THEME, ...(props.theme || {}) };
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const portrait = props.aspectRatio === "9:16";
  const currentSec = frame / fps;

  // Active jump-cut punch-in zoom
  const activeCut = (props.timelineCuts || []).find(
    (c) => currentSec >= c.startSec && currentSec < c.endSec
  );
  const punchZoom = activeCut?.zoomScale || 1.0;

  const hasScreen = Boolean(props.screenFile);
  const effectiveLayout =
    (props.layout === "split_vertical" || props.layout === "pip") && !hasScreen
      ? "cutaway"
      : props.layout;

  // Opening Speaker Lower-Third (0.35s -> 4.6s)
  const showLowerThird =
    Boolean(props.speakerTitle || props.brand?.brandName) && currentSec >= 0.3 && currentSec <= 4.8;
  const ltEnter = spring({
    frame: Math.max(0, frame - Math.round(0.3 * fps)),
    fps,
    config: { damping: 16, stiffness: 140 },
  });
  const ltExit = interpolate(currentSec, [4.2, 4.8], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const progress = Math.min(100, Math.max(0, (frame / Math.max(1, durationInFrames - 1)) * 100));

  return (
    <AbsoluteFill style={{ backgroundColor: "#060B16", fontFamily: FONT_SANS, overflow: "hidden" }}>
      {/* LAYOUT 1: FULL-SCREEN SPEAKER + J/L-CUT B-ROLL CUTAWAYS */}
      {effectiveLayout === "cutaway" && props.arollFile && (
        <AbsoluteFill>
          <OffthreadVideo
            muted
            src={staticFile(props.arollFile)}
            style={{
              width: "100%",
              height: "100%",
              objectFit: "cover",
              transform: `scale(${punchZoom})`,
            }}
          />
          <AbsoluteFill
            style={{
              background:
                "linear-gradient(180deg, rgba(6,11,22,0.22) 0%, transparent 32%, transparent 68%, rgba(6,11,22,0.74) 100%)",
            }}
          />
        </AbsoluteFill>
      )}

      {/* LAYOUT 2: SPLIT SCREEN (TOP DEMO / BOTTOM SPEAKER IN 9:16, LEFT DEMO / RIGHT SPEAKER IN 16:9) */}
      {effectiveLayout === "split_vertical" && props.arollFile && props.screenFile && (
        <AbsoluteFill style={{ flexDirection: portrait ? "column" : "row" }}>
          <div style={{ flex: portrait ? 1.12 : 1.35, position: "relative", overflow: "hidden" }}>
            <OffthreadVideo
              muted
              src={staticFile(props.screenFile)}
              style={{ width: "100%", height: "100%", objectFit: "cover" }}
            />
          </div>
          <div
            style={{
              width: portrait ? "100%" : 5,
              height: portrait ? 5 : "100%",
              background: `linear-gradient(90deg, ${theme.primary}, ${theme.accent})`,
              boxShadow: `0 0 18px ${theme.primary}`,
              zIndex: 25,
            }}
          />
          <div style={{ flex: 0.88, position: "relative", overflow: "hidden" }}>
            <OffthreadVideo
              muted
              src={staticFile(props.arollFile)}
              style={{
                width: "100%",
                height: "100%",
                objectFit: "cover",
                transform: `scale(${punchZoom})`,
              }}
            />
          </div>
        </AbsoluteFill>
      )}

      {/* LAYOUT 3: PICTURE-IN-PICTURE (FULL SCREEN DEMO + ROUNDED SPEAKER CARD) */}
      {effectiveLayout === "pip" && props.arollFile && props.screenFile && (
        <AbsoluteFill>
          <OffthreadVideo
            muted
            src={staticFile(props.screenFile)}
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
          />
          <div
            style={{
              position: "absolute",
              right: portrait ? 42 : 58,
              bottom: portrait ? 240 : 128,
              width: portrait ? 320 : 390,
              height: portrait ? 420 : 250,
              borderRadius: 28,
              overflow: "hidden",
              border: `3px solid ${theme.primary}`,
              boxShadow: `0 24px 60px rgba(0,0,0,0.6), 0 0 28px ${hexAlpha(theme.primary, 0.35)}`,
              zIndex: 28,
            }}
          >
            <OffthreadVideo
              muted
              src={staticFile(props.arollFile)}
              style={{
                width: "100%",
                height: "100%",
                objectFit: "cover",
                transform: `scale(${punchZoom})`,
              }}
            />
          </div>
        </AbsoluteFill>
      )}

      {/* J/L-CUT B-ROLL CUTAWAYS (Active in cutaway mode) */}
      {effectiveLayout === "cutaway" &&
        (props.cutaways || []).map((cw) => {
          const fromFrame = Math.max(0, Math.round(cw.startSec * fps));
          const durFrames = Math.max(15, Math.round((cw.endSec - cw.startSec) * fps));
          return (
            <Sequence key={cw.id} from={fromFrame} durationInFrames={durFrames}>
              <CutawayClipLayer item={cw} theme={theme} portrait={portrait} />
            </Sequence>
          );
        })}

      {/* TIMED MOTION CALLOUT CARDS */}
      {(props.callouts || []).map((co) => {
        const fromFrame = Math.max(0, Math.round(co.startSec * fps));
        const durFrames = Math.max(18, Math.round((co.endSec - co.startSec) * fps));
        return (
          <Sequence key={co.id} from={fromFrame} durationInFrames={durFrames}>
            <CalloutCardLayer item={co} theme={theme} portrait={portrait} />
          </Sequence>
        );
      })}

      {/* OPENING SPEAKER LOWER-THIRD */}
      {showLowerThird && (
        <div
          style={{
            position: "absolute",
            left: portrait ? 48 : 68,
            bottom: portrait ? 245 : 138,
            padding: "16px 26px",
            borderRadius: 20,
            background: "rgba(6, 11, 22, 0.86)",
            borderLeft: `5px solid ${theme.accent}`,
            boxShadow: "0 18px 44px rgba(0,0,0,0.5)",
            backdropFilter: "blur(10px)",
            zIndex: 36,
            opacity: ltEnter * ltExit,
            transform: `translateX(${interpolate(ltEnter, [0, 1], [-36, 0])}px)`,
          }}
        >
          <div style={{ fontSize: portrait ? 28 : 25, fontWeight: 800, color: "#F8FAFC" }}>
            {props.speakerTitle || props.brand?.brandName}
          </div>
          {(props.speakerSubtitle || props.brand?.channelHandle) && (
            <div style={{ fontSize: 18, fontWeight: 600, color: theme.primary, marginTop: 4 }}>
              {props.speakerSubtitle || props.brand?.channelHandle}
            </div>
          )}
        </div>
      )}

      <BrandWatermark brand={props.brand} portrait={portrait} />

      <StudioCaptions
        captions={props.captions || []}
        styleMode={props.captionStyle || "karaoke_glow"}
        theme={theme}
        portrait={portrait}
      />

      <div
        style={{
          position: "absolute",
          bottom: 0,
          left: 0,
          right: 0,
          height: 6,
          background: "rgba(255,255,255,0.12)",
          zIndex: 60,
        }}
      >
        <div
          style={{
            height: "100%",
            width: `${progress}%`,
            background: `linear-gradient(90deg, ${theme.primary} 0%, ${theme.accent} 55%, ${theme.secondary} 100%)`,
          }}
        />
      </div>
    </AbsoluteFill>
  );
};
