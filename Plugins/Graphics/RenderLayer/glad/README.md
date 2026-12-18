glad 2.0.8's Vulkan loader for ReShade's Vulkan layer (ThirdParty/reshade/source/vulkan), generated with ReShade's own
options (ThirdParty/reshade/deps/glad.vcxproj: its API and extension lists, multi-context) and the current Khronos spec:

    python -m glad --out-path <dir> --api gl:compatibility=4.6,wgl=1.0,vulkan=1.4 --extensions <glad.vcxproj lists> c --mx

Only the Vulkan part is kept (include/glad/vulkan.h, include/vk_platform.h, include/KHR/khrplatform.h, src/vulkan.c);
RenderLayer has no OpenGL layer.
