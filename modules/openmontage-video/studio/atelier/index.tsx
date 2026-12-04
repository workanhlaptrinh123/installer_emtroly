import React from "react";
import { Composition, CalculateMetadataFunction, registerRoot } from "remotion";
import { MinimalStudioReel, MinimalReelProps, DEFAULT_MINIMAL_PROPS } from "./MinimalStudioReel";
import { StudioProReel, StudioProReelProps, DEFAULT_STUDIO_PRO_PROPS } from "./StudioProReel";
import {
  StudioFootageReel,
  StudioFootageReelProps,
  DEFAULT_STUDIO_FOOTAGE_PROPS,
} from "./StudioFootageReel";

function resolveDims(aspectRatio?: string): { width: number; height: number } {
  if (aspectRatio === "9:16") return { width: 1080, height: 1920 };
  if (aspectRatio === "1:1") return { width: 1080, height: 1080 };
  return { width: 1920, height: 1080 };
}

const calcMinimalMeta: CalculateMetadataFunction<MinimalReelProps> = ({ props }) => {
  const fps = 30;
  const durSec = Math.max(6, Math.min(180, Number(props.durationSeconds || 10)));
  const { width, height } = resolveDims(props.aspectRatio);
  return { fps, durationInFrames: Math.round(durSec * fps), width, height };
};

const calcStudioProMeta: CalculateMetadataFunction<StudioProReelProps> = ({ props }) => {
  const fps = 30;
  const durSec = Math.max(6, Math.min(300, Number(props.durationSeconds || 18)));
  const { width, height } = resolveDims(props.aspectRatio);
  return { fps, durationInFrames: Math.round(durSec * fps), width, height };
};

const calcFootageMeta: CalculateMetadataFunction<StudioFootageReelProps> = ({ props }) => {
  const fps = 30;
  const durSec = Math.max(2, Math.min(600, Number(props.durationSeconds || 12)));
  const { width, height } = resolveDims(props.aspectRatio);
  return { fps, durationInFrames: Math.round(durSec * fps), width, height };
};

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="StudioProReel"
        component={StudioProReel}
        durationInFrames={540}
        fps={30}
        width={1920}
        height={1080}
        defaultProps={DEFAULT_STUDIO_PRO_PROPS}
        calculateMetadata={calcStudioProMeta}
      />
      <Composition
        id="StudioFootageReel"
        component={StudioFootageReel}
        durationInFrames={360}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={DEFAULT_STUDIO_FOOTAGE_PROPS}
        calculateMetadata={calcFootageMeta}
      />
      <Composition
        id="MinimalStudioReel"
        component={MinimalStudioReel}
        durationInFrames={300}
        fps={30}
        width={1920}
        height={1080}
        defaultProps={DEFAULT_MINIMAL_PROPS}
        calculateMetadata={calcMinimalMeta}
      />
    </>
  );
};

registerRoot(RemotionRoot);
