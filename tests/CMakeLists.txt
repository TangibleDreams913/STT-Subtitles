find_package(Qt6 REQUIRED COMPONENTS Test)

qt_add_executable(tst_jsonlineparser
    tst_jsonlineparser.cpp
    ${PROJECT_SOURCE_DIR}/src/worker/JsonLineParser.h
    ${PROJECT_SOURCE_DIR}/src/worker/JsonLineParser.cpp
)

set_target_properties(tst_jsonlineparser PROPERTIES
    WIN32_EXECUTABLE FALSE
)

target_include_directories(tst_jsonlineparser PRIVATE
    ${PROJECT_SOURCE_DIR}/src/worker
)

target_link_libraries(tst_jsonlineparser PRIVATE
    Qt6::Core
    Qt6::Test
)

add_test(NAME tst_jsonlineparser COMMAND tst_jsonlineparser)

qt_add_executable(tst_workerclient_realtime
    tst_workerclient_realtime.cpp
    ${PROJECT_SOURCE_DIR}/src/worker/WorkerClient.h
    ${PROJECT_SOURCE_DIR}/src/worker/WorkerClient.cpp
    ${PROJECT_SOURCE_DIR}/src/worker/JsonLineParser.h
    ${PROJECT_SOURCE_DIR}/src/worker/JsonLineParser.cpp
)

set_target_properties(tst_workerclient_realtime PROPERTIES
    WIN32_EXECUTABLE FALSE
)

target_include_directories(tst_workerclient_realtime PRIVATE
    ${PROJECT_SOURCE_DIR}/src/worker
)

target_link_libraries(tst_workerclient_realtime PRIVATE
    Qt6::Core
    Qt6::Test
)

add_test(NAME tst_workerclient_realtime COMMAND tst_workerclient_realtime)

qt_add_executable(tst_workerclient_live
    tst_workerclient_live.cpp
    ${PROJECT_SOURCE_DIR}/src/worker/WorkerClient.h
    ${PROJECT_SOURCE_DIR}/src/worker/WorkerClient.cpp
    ${PROJECT_SOURCE_DIR}/src/worker/JsonLineParser.h
    ${PROJECT_SOURCE_DIR}/src/worker/JsonLineParser.cpp
)

set_target_properties(tst_workerclient_live PROPERTIES
    WIN32_EXECUTABLE FALSE
)

target_include_directories(tst_workerclient_live PRIVATE
    ${PROJECT_SOURCE_DIR}/src/worker
)

target_link_libraries(tst_workerclient_live PRIVATE
    Qt6::Core
    Qt6::Test
)

add_test(NAME tst_workerclient_live COMMAND tst_workerclient_live)
