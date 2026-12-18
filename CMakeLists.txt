cmake_minimum_required(VERSION 3.28)

project(STTSubtitles VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

if(MSVC)
    add_compile_options(/utf-8)
endif()

find_package(Qt6 6.8 REQUIRED COMPONENTS Core Gui Quick QuickControls2)

qt_standard_project_setup(REQUIRES 6.8)

qt_add_executable(STTSubtitles
    src/main.cpp
    src/worker/JsonLineParser.h
    src/worker/JsonLineParser.cpp
    src/worker/WorkerClient.h
    src/worker/WorkerClient.cpp
)

set_target_properties(STTSubtitles PROPERTIES
    OUTPUT_NAME "STTSubtitles"
    WIN32_EXECUTABLE TRUE
)

target_include_directories(STTSubtitles PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/src
)

target_link_libraries(STTSubtitles PRIVATE
    Qt6::Core
    Qt6::Gui
    Qt6::Quick
    Qt6::QuickControls2
)

set_source_files_properties(qml/Main.qml PROPERTIES QT_RESOURCE_ALIAS "Main.qml")
set_source_files_properties(qml/theme/Theme.qml PROPERTIES QT_RESOURCE_ALIAS "theme/Theme.qml")

qt_add_qml_module(STTSubtitles
    URI SttSubtitles
    VERSION 1.0
    QML_FILES
        qml/Main.qml
        qml/theme/Theme.qml
)

include(CTest)
if(BUILD_TESTING AND EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/tests/CMakeLists.txt")
    add_subdirectory(tests)
endif()
