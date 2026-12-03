import React from "react";
import { Composition, CalculateMetadataFunction, registerRoot } from "remotion";
import { MinimalStudioReel, MinimalReelProps, DEFAULT_MINIMAL_PROPS } from "./MinimalStudioReel";

const calculateMetadata: CalculateMetadataFunction<MinimalReelProps> = ({ props }) => {
  const fps = 30;
  const durSec = Math.max(6, Math.min(90, Number(props.durationSeconds || 10)));
  const portrait = props.aspectRatio === "9:16";
  return {
    fps,
    durationInFrames: Math.round(durSec * fps),
    width: portrait ? 1080 : 1920,
    height: portrait ? 1920 : 1080,
  };
};

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="MinimalStudioReel"
        component={MinimalStudioReel}
        durationInFrames={300}
        fps={30}
        width={1920}
        height={1080}
        defaultProps={DEFAULT_MINIMAL_PROPS}
        calculateMetadata={calculateMetadata}
      />
    </>
  );
};

registerRoot(RemotionRoot);
