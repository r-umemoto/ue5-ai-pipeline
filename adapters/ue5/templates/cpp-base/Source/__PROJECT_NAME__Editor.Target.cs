using UnrealBuildTool;
using System.Collections.Generic;

public class {{PROJECT_NAME}}EditorTarget : TargetRules
{
	public {{PROJECT_NAME}}EditorTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Editor;
		DefaultBuildSettings = BuildSettingsVersion.V5;
		IncludeOrderVersion = EngineIncludeOrderVersion.{{UE_INCLUDE_ORDER}};
		ExtraModuleNames.Add("{{PROJECT_NAME}}");
	}
}
